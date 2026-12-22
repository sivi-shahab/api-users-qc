"""Ambil rekaman .gsm dari server rekaman (SCP), konversi ke .wav (ffmpeg), simpan di
RECORDING_OUT_DIR (default /data/tmp) sebagai {tiket_id}.wav.

Mengikuti alur process_recording.py (Job-Scheduler-STT), tanpa update status DB.
"""
import logging
import os
import re
import shutil
import stat
import subprocess as sp
import tempfile
import threading
import time
from pathlib import Path

from .settings import settings

log = logging.getLogger("api_users_qc.recording")

# tiket_id dipakai sebagai nama file -> cegah path traversal
_SAFE_TIKET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
# file_path dari DB dikirim ke scp -> hanya path absolut dengan karakter aman
_SAFE_REMOTE_PATH = re.compile(r"^/[A-Za-z0-9._/@+=,-]+$")


class RecordingError(Exception):
    """Gagal menyiapkan rekaman. `code` untuk logging/pemetaan error di pemanggil."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _validate_inputs(tiket_id: str, file_path: str) -> None:
    if not _SAFE_TIKET_ID.match(tiket_id or ""):
        raise RecordingError("invalid_tiket_id", f"tiket_id tidak valid: {tiket_id!r}")
    if not _SAFE_REMOTE_PATH.match(file_path or "") or ".." in file_path.split("/"):
        raise RecordingError("invalid_file_path", f"file_path tidak valid: {file_path!r}")


def _usable_ssh_key() -> Path:
    """SSH key harus 0600. Di k8s Secret (read-only) disalin ke tmp dulu."""
    if not settings.RECORDING_SSH_KEY:
        raise RecordingError("not_configured", "RECORDING_SSH_KEY belum diset")
    src = Path(settings.RECORDING_SSH_KEY).expanduser()
    if not src.is_file():
        raise RecordingError("ssh_key_missing", f"SSH key tidak ditemukan: {src}")
    if stat.S_IMODE(src.stat().st_mode) == 0o600:
        return src
    try:
        os.chmod(src, 0o600)
        return src
    except OSError:
        dst = Path(tempfile.gettempdir()) / f"rec_{src.name}"
        try:
            shutil.copyfile(src, dst)
            os.chmod(dst, 0o600)
            return dst
        except OSError as e:
            raise RecordingError("ssh_key_unusable", f"Gagal menyiapkan SSH key: {e}") from e


def _scp_gsm(remote_path: str, local_path: Path) -> None:
    if not (settings.RECORDING_REMOTE_HOST and settings.RECORDING_REMOTE_USER):
        raise RecordingError("not_configured", "RECORDING_REMOTE_HOST/USER belum diset")
    key = _usable_ssh_key()
    cmd = [
        "scp", "-i", str(key),
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "ConnectTimeout=15",
        "-o", "ServerAliveInterval=10",
        "-o", "ServerAliveCountMax=3",
        "--",
        f"{settings.RECORDING_REMOTE_USER}@{settings.RECORDING_REMOTE_HOST}:{remote_path}",
        str(local_path),
    ]
    attempts = settings.RECORDING_SCP_RETRIES + 1
    last = ""
    for attempt in range(1, attempts + 1):
        try:
            t0 = time.time()
            sp.run(cmd, check=True, stdout=sp.PIPE, stderr=sp.STDOUT, text=True,
                   timeout=settings.RECORDING_TIMEOUT_SEC)
            if local_path.exists() and local_path.stat().st_size > 0:
                log.info("SCP OK %s (%.2fs, %d bytes)", remote_path, time.time() - t0,
                         local_path.stat().st_size)
                return
            last = "file hasil kosong/tidak ada"
            local_path.unlink(missing_ok=True)
        except sp.CalledProcessError as e:
            last = (e.stdout or "").strip()
        except sp.TimeoutExpired:
            last = f"timeout {settings.RECORDING_TIMEOUT_SEC}s"
        log.warning("SCP gagal (%d/%d) %s: %s", attempt, attempts, remote_path, last)
        if attempt < attempts:
            time.sleep(1.2 * attempt)
    raise RecordingError("scp_failed", f"SCP gagal setelah {attempts} percobaan: {last}")


def _duration(path: Path) -> float | None:
    if not shutil.which("ffprobe"):
        return None
    try:
        r = sp.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                   stdout=sp.PIPE, stderr=sp.STDOUT, text=True, check=True, timeout=30)
        return float(r.stdout.strip())
    except (sp.SubprocessError, ValueError):
        return None


def _is_valid_wav(path: Path) -> bool:
    """size > 0 dan (bila ffprobe ada) durasi >= RECORDING_MIN_DURATION_SEC."""
    if not path.exists() or path.stat().st_size <= 0:
        return False
    if not shutil.which("ffprobe"):
        return True
    dur = _duration(path)
    return dur is not None and dur >= settings.RECORDING_MIN_DURATION_SEC


def _convert(local_gsm: Path, out_wav: Path) -> None:
    if not shutil.which("ffmpeg"):
        raise RecordingError("ffmpeg_missing", "ffmpeg tidak ditemukan")
    cmd = ["ffmpeg", "-y", "-i", str(local_gsm),
           "-ar", str(settings.RECORDING_WAV_SR), "-ac", str(settings.RECORDING_WAV_AC),
           "-c:a", "pcm_s16le", str(out_wav)]
    try:
        sp.run(cmd, check=True, stdout=sp.PIPE, stderr=sp.STDOUT, text=True,
               timeout=settings.RECORDING_TIMEOUT_SEC)
    except sp.CalledProcessError as e:
        out_wav.unlink(missing_ok=True)
        raise RecordingError("ffmpeg_failed", (e.stdout or "")[-500:]) from e
    except sp.TimeoutExpired as e:
        out_wav.unlink(missing_ok=True)
        raise RecordingError("ffmpeg_timeout", f"timeout {settings.RECORDING_TIMEOUT_SEC}s") from e
    if not _is_valid_wav(out_wav):
        out_wav.unlink(missing_ok=True)
        raise RecordingError("empty_output", "hasil konversi kosong / terlalu pendek (GSM rusak?)")


def fetch_recording_wav(tiket_id: str, file_path: str) -> Path:
    """SCP file_path (.gsm) dari server rekaman -> ffmpeg -> {RECORDING_OUT_DIR}/{tiket_id}.wav.

    Idempoten: WAV final yang sudah ada dan valid langsung dikembalikan. File sementara
    (.gsm dan .wav setengah jadi) selalu dibersihkan. Melempar RecordingError bila gagal.
    """
    tiket_id, file_path = (tiket_id or "").strip(), (file_path or "").strip()
    _validate_inputs(tiket_id, file_path)

    out_dir = Path(settings.RECORDING_OUT_DIR)
    final_wav = out_dir / f"{tiket_id}.wav"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise RecordingError("out_dir_unwritable", f"{out_dir}: {e}") from e

    if _is_valid_wav(final_wav):
        try:
            os.utime(final_wav)  # umur dihitung dari pemakaian terakhir (lihat cleanup)
        except OSError:
            pass
        log.info("[tiket=%s] WAV sudah ada & valid: %s", tiket_id, final_wav)
        return final_wav
    final_wav.unlink(missing_ok=True)  # sisa run gagal (0 byte / durasi 0)

    with tempfile.TemporaryDirectory(prefix="rec_", dir=out_dir) as work:
        work_dir = Path(work)
        local_gsm = work_dir / os.path.basename(file_path)
        tmp_wav = work_dir / f"{tiket_id}.tmp.wav"
        _scp_gsm(file_path, local_gsm)
        _convert(local_gsm, tmp_wav)
        try:
            tmp_wav.replace(final_wav)  # satu filesystem (work dir di dalam out_dir) -> atomik
        except OSError as e:
            raise RecordingError("move_failed", f"{tmp_wav} -> {final_wav}: {e}") from e

    log.info("[tiket=%s] OK -> %s", tiket_id, final_wav)
    return final_wav


# ---------------------------------------------------------------------------
# Pembersihan otomatis
# ---------------------------------------------------------------------------
# Hanya file {nama-aman}.wav langsung di RECORDING_OUT_DIR dan sisa folder kerja rec_*.
# File/folder lain, symlink, dan subfolder lain TIDAK disentuh.
_SAFE_WAV = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.wav$")


def resolve_wav(filename: str) -> Path | None:
    """Path berkas .wav biasa di RECORDING_OUT_DIR, atau None. Nama dengan '/' / '..' dan
    symlink ditolak. Memperbarui mtime agar berkas yang sedang dipakai tidak dibersihkan."""
    if len(filename) > 133 or not _SAFE_WAV.match(filename):
        return None
    path = Path(settings.RECORDING_OUT_DIR) / filename
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
    except (FileNotFoundError, NotADirectoryError):
        return None
    try:
        os.utime(path)
    except OSError:
        pass
    return path


def _delete_if_expired(entry: os.DirEntry, cutoff: float) -> int | None:
    """Hapus .wav atau folder kerja rec_* yang mtime-nya sebelum `cutoff`.
    Mengembalikan byte yang dibebaskan (0 untuk folder), atau None bila entri dilewati."""
    if entry.is_symlink():
        return None
    st = entry.stat(follow_symlinks=False)
    if st.st_mtime >= cutoff:
        return None
    if entry.is_file(follow_symlinks=False) and _SAFE_WAV.match(entry.name):
        os.unlink(entry.path)
        return st.st_size
    if entry.is_dir(follow_symlinks=False) and entry.name.startswith("rec_"):
        shutil.rmtree(entry.path)
        return 0
    return None


def cleanup_old_recordings(max_age_hours: float | None = None, now: float | None = None) -> dict:
    """Hapus .wav (dan folder kerja rec_* sisa crash) yang mtime-nya lebih tua dari
    RECORDING_RETENTION_HOURS. Aman dijalankan bersamaan dari beberapa replika."""
    hours = settings.RECORDING_RETENTION_HOURS if max_age_hours is None else max_age_hours
    result = {"deleted": 0, "bytes": 0, "errors": 0}
    out_dir = Path(settings.RECORDING_OUT_DIR)
    if hours <= 0 or not out_dir.is_dir():
        return result
    cutoff = (time.time() if now is None else now) - hours * 3600

    try:
        entries = list(os.scandir(out_dir))
    except OSError as e:
        log.warning("Cleanup: gagal membaca %s: %s", out_dir, e)
        result["errors"] += 1
        return result

    for entry in entries:
        try:
            freed = _delete_if_expired(entry, cutoff)
        except FileNotFoundError:
            continue  # sudah dihapus replika lain
        except OSError as e:
            result["errors"] += 1
            log.warning("Cleanup: gagal menghapus %s: %s", entry.path, e)
            continue
        if freed is not None:
            result["deleted"] += 1
            result["bytes"] += freed

    if result["deleted"] or result["errors"]:
        log.info("Cleanup %s: hapus %d file (%d bytes), error %d, batas umur %.1f jam",
                 out_dir, result["deleted"], result["bytes"], result["errors"], hours)
    return result


_stop = threading.Event()
_thread: threading.Thread | None = None


def _cleanup_loop() -> None:
    while not _stop.is_set():
        try:
            cleanup_old_recordings()
        except Exception:  # loop tidak boleh mati
            log.exception("Cleanup: error tak terduga")
        _stop.wait(max(settings.RECORDING_CLEANUP_INTERVAL_MIN, 0.01) * 60)


def start_cleanup_loop() -> None:
    """Jalankan pembersihan sekarang lalu berulang tiap RECORDING_CLEANUP_INTERVAL_MIN."""
    global _thread
    if settings.RECORDING_RETENTION_HOURS <= 0 or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_cleanup_loop, name="recording-cleanup", daemon=True)
    _thread.start()


def stop_cleanup_loop() -> None:
    _stop.set()
