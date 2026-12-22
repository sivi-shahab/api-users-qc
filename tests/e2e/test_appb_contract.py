"""(Opsional) Kontrak App B <-> App C lewat folder bersama, memakai modul ASLI App B.
Butuh: modul audio_playback.py App B di PYTHONPATH + env AUDIO_*; dijalankan oleh run.sh bila APPB_MODULE diset."""
import os
import sys
import requests
import audio_playback as ap

fails = []
def check(n, c, i=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f" -> {i}")); (not c) and fails.append(n)

items = ap.describe(ap.fetch_recordings("A1"))
oks = [i for i in items if i["ok"]]
check("App B: 3 ok terlihat di folder bersama + T3 scp_failed", len(oks) == 3 and [i["error"] for i in items if not i["ok"]] == ["scp_failed"], items)
ids = ap.tiket_ids_of("A1")
check("App B: kepemilikan berkas cocok", all(ap.belongs_to(i["filename"], ids) for i in oks), ids)
data = open(ap.resolve("T2_1.wav"), "rb").read()
check("App B: bisa membaca isi WAV", data[:4] == b"RIFF", data[:4])
base = ap._base_url()
tok = requests.post(base + "/auth/login", json={"nip": os.environ["AUDIO_RECORDING_API_NIP"], "password": os.environ["AUDIO_RECORDING_API_PASSWORD"]}).json()["access_token"]
r = requests.get(base + "/ticket-recording/download/T2_1.wav", headers={"Authorization": "Bearer " + tok})
check("isi download identik dengan berkas di folder bersama", r.status_code == 200 and r.content == data, r.status_code)
print("\nSEMUA LULUS" if not fails else f"\n{len(fails)} GAGAL: {fails}")
sys.exit(1 if fails else 0)
