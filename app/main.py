from fastapi import FastAPI, HTTPException, Depends, Response, Header,  Path, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session
from uuid import uuid4
from datetime import datetime
from pydantic import BaseModel
from .settings import settings
from .database import Base, engine, SessionLocal
from .models import User
from .schemas import LoginRequest, TokenResponse, MeResponse, Ticket, TicketList, TicketRecordingList, TicketRecordingFetch
from .security import verify_password, create_access_token
from .recording import fetch_recording_wav, RecordingError, start_cleanup_loop, stop_cleanup_loop, resolve_wav
from concurrent.futures import ThreadPoolExecutor
from .deps import get_db, get_current_user, oauth2_scheme, revoke, require_admin
from typing import List, Optional
from sqlalchemy import text, bindparam
from math import ceil
from collections import Counter
# =============================================================================
from datetime import date


import jwt
from jwt import ExpiredSignatureError, PyJWTError


PAGE_DESC = "Nomor halaman (1-based)"

app = FastAPI(title="Auth API (NIP/Password)")

# DB init
Base.metadata.create_all(bind=engine)

# CORS
print("masuk cors")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,  # dari env CORS_ORIGINS (dipisah koma)
    allow_credentials=True,                            # true jika pakai cookie/session
    allow_methods=["*"],
    allow_headers=["*"],
    max_age=600,
)
print(app)
print("after cors")

# Seed
from .seed import ensure_seed

class LogoutRequest(BaseModel):
    token: Optional[str] = None  # token opsional via body

def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None

@app.on_event("startup")
def on_startup():
    with SessionLocal() as db:
        ensure_seed(db)
    start_cleanup_loop()


@app.on_event("shutdown")
def on_shutdown():
    stop_cleanup_loop()

@app.post("/admin/reseed")
def admin_reseed(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Tambahkan user SEED yang belum ada. Hanya untuk NIP di env ADMIN_NIPS."""
    return {"ok": True, **ensure_seed(db)}

@app.post("/auth/login", response_model=TokenResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.nip == req.nip).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="NIP atau password salah")
    jti = str(uuid4())
    token = create_access_token(sub=user.nip, jti=jti)
    # expires_in yang sama dengan expiry token
    return TokenResponse(access_token=token, expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)



@app.post("/auth/logout")
def logout(
    req: Optional[LogoutRequest] = None,
    authorization: Optional[str] = Header(default=None),
):
    token = _extract_bearer(authorization) or (req.token if req else None)
    if not token:
        raise HTTPException(400, detail="Token tidak ditemukan (kirim via Authorization Bearer atau body.token)")
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALG])
        jti = payload.get("jti"); exp_ts = payload.get("exp"); sub = payload.get("sub")
        if not jti or not exp_ts:
            raise HTTPException(400, detail="Token tidak valid (tanpa jti/exp)")
        from .deps import revoke  # atau impor di atas
        revoke(jti, datetime.fromtimestamp(exp_ts))
        return {"message": "Logged out", "revoked_jti": jti, "sub": sub, "exp": exp_ts}
    except ExpiredSignatureError:
        return {"message": "Token sudah kedaluwarsa (dianggap logged out)"}
    except PyJWTError:
        raise HTTPException(400, detail="Token tidak valid")

@app.get("/me", response_model=MeResponse)
def me(current: User = Depends(get_current_user)):
    return MeResponse(nip=current.nip, name=current.name)
    
# -------------------------------------------------
# TICKETS
# -------------------------------------------------
_BASE_SELECT = """
SELECT
  julian_mis_date,
  id,
  tiket_id,
  file_path,
  campaign,
  agent_id,
  status::text AS status,
  created_by,
  created_time,
  a_number,
  context
FROM dashboard.recording_tms_api
"""


@app.get("/tickets-daily")
def list_tickets_daily(
    load_date: date = Query(None, description="Filter tanggal spesifik (YYYY-MM-DD). Kosong = kemarin (bila tak ada search)."),
    tiket_id: str = Query(None, description="Cari tiket_id / id (substring, case-insensitive)."),
    campaign: str = Query(None, description="Cari campaign (substring, case-insensitive)."),
    page: int = Query(1, ge=1, description=PAGE_DESC),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * limit
    params = {"limit": limit, "offset": offset}

    conds = []
    if load_date is not None:
        # Range (sargable) agar index load_date bisa dipakai, bukan load_date::date
        conds.append("load_date >= :ld AND load_date < (CAST(:ld AS date) + 1)")
        params["ld"] = load_date
    if tiket_id:
        conds.append("(tiket_id ILIKE :tid OR id ILIKE :tid)")
        params["tid"] = f"%{tiket_id}%"
    if campaign:
        conds.append("campaign ILIKE :camp")
        params["camp"] = f"%{campaign}%"

    if conds:
        where_clause = "WHERE " + " AND ".join(conds)
    else:
        # Default: hanya load_date = KEMARIN (H-1) zona WIB.
        where_clause = (
            "WHERE load_date >= ((now() AT TIME ZONE 'Asia/Jakarta')::date - 1) "
            "AND load_date < (now() AT TIME ZONE 'Asia/Jakarta')::date"
        )

    sql_items = f"""
        SELECT
            tiket_id, file_path, julian_mis_date, mis_date, id, prospect_id,
            customer_id, cust_name, campaign, agent_id, status, created_by,
            created_time, created_date, recording_customer_id,
            recording_created_time, a_number, context, source_api, load_date,
            status_data, error_message,
            EXTRACT(EPOCH FROM inserted_at) AS inserted_at,
            EXTRACT(EPOCH FROM processed_at) AS processed_at
        FROM dashboard.recording_tms_api
        {where_clause}
        ORDER BY recording_tms_api.inserted_at DESC NULLS LAST
        LIMIT :limit OFFSET :offset
    """
    sql_count = f"SELECT COUNT(1) FROM dashboard.recording_tms_api {where_clause}"

    items = db.execute(text(sql_items), params).mappings().all()
    total = db.execute(text(sql_count), params).scalar_one()
    total_pages = ceil(total / limit) if total > 0 else 1

    formatted_items = []
    for row in items:
        d = dict(row)
        if d.get("inserted_at") is not None:
            d["inserted_at"] = int(d["inserted_at"])
        if d.get("processed_at") is not None:
            d["processed_at"] = int(d["processed_at"])
        formatted_items.append(d)

    return {
        "mode": "filtered" if conds else "yesterday",
        "load_date": str(load_date) if load_date else None,
        "page": page,
        "total": total,
        "total_pages": total_pages,
        "items": formatted_items,
    }
@app.get("/tickets-history")
def list_history_tickets(
    page: int = Query(1, ge=1, description=PAGE_DESC),
    q: str = Query(None, description="Pencarian berdasarkan ID"),
    db: Session = Depends(get_db),
):
    PAGE_SIZE = 50
    offset = (page - 1) * PAGE_SIZE
    
    # Base query dengan kondisi WHERE dinamis
    where_clause = ""
    params = {"limit": PAGE_SIZE, "offset": offset}
    
    # Tambahkan kondisi pencarian jika parameter q ada
    if q:
        where_clause = "WHERE id ILIKE :search"
        params["search"] = f"%{q}%"
    
    sql_items = f"""
    SELECT 
        tiket_id, file_path, julian_mis_date, mis_date, id, prospect_id, 
        customer_id, cust_name, campaign, agent_id, status, created_by, 
        created_time, created_date, recording_customer_id, recording_created_time, 
        a_number, context, source_api, load_date, status_data, error_message, 
        EXTRACT(EPOCH FROM inserted_at) as inserted_at,
        EXTRACT(EPOCH FROM processed_at) as processed_at
    FROM dashboard.recording_tms_api 
    {where_clause}
    ORDER BY recording_tms_api.inserted_at DESC
    LIMIT :limit OFFSET :offset
    """
    
    sql_count = f"""
    SELECT COUNT(1) 
    FROM dashboard.recording_tms_api 
    {where_clause}
    """
    
    items = db.execute(text(sql_items), params).mappings().all()
    total = db.execute(text(sql_count), params).scalar_one()
    total_pages = ceil(total / PAGE_SIZE) if total > 0 else 1
    
    # Konversi dari decimal ke int untuk timestamp
    formatted_items = []
    for row in items:
        item_dict = dict(row)
        
        # Konversi dari decimal ke int
        if item_dict.get('processed_at') is not None:
            item_dict['processed_at'] = int(item_dict['processed_at'])
        if item_dict.get('inserted_at') is not None:
            item_dict['inserted_at'] = int(item_dict['inserted_at'])
            
        formatted_items.append(item_dict)
    
    return {
        "total": total,
        "total_pages": total_pages,
        "items": formatted_items
    }

MAX_RECORDINGS_PER_REQUEST = 20
RECORDING_WORKERS = 4


def _fetch_one(tiket_id: str, file_path: str, name: str) -> dict:
    item = {"tiket_id": tiket_id, "file_path": file_path}
    try:
        wav = fetch_recording_wav(name, file_path)
        return {**item, "ok": True, "wav_path": str(wav)}
    except RecordingError as e:
        return {**item, "ok": False, "error": e.code, "detail": e.message[:300]}
    except Exception as e:  # jangan sampai satu file menjatuhkan seluruh request
        return {**item, "ok": False, "error": "unexpected", "detail": str(e)[:300]}


@app.post("/ticket-recording/{id}", response_model=TicketRecordingFetch)
def fetch_ticket_recordings(
    id: str = Path(..., description="id (persis). Semua file_path dari semua tiket_id-nya diambil."),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Ambil semua file_path milik `id`, SCP dari server rekaman, konversi ke .wav,
    simpan di RECORDING_OUT_DIR (default /data/tmp) sebagai {tiket_id}.wav
    (bila satu tiket_id punya >1 file: {tiket_id}_1.wav, {tiket_id}_2.wav, ...).
    Idempoten: WAV yang sudah ada & valid tidak diambil ulang.
    """
    rows = db.execute(text("""
        SELECT DISTINCT tiket_id, file_path
        FROM dashboard.recording_tms_api
        WHERE id = :id AND file_path IS NOT NULL AND file_path <> ''
        ORDER BY tiket_id, file_path
    """), {"id": id}).mappings().all()
    db.close()  # lepas koneksi ke pool; proses di bawah bisa makan waktu

    if not rows:
        raise HTTPException(status_code=404, detail=f"Tidak ada rekaman untuk id '{id}'")
    if len(rows) > MAX_RECORDINGS_PER_REQUEST:
        raise HTTPException(
            status_code=413,
            detail=f"id '{id}' punya {len(rows)} rekaman (maks {MAX_RECORDINGS_PER_REQUEST} per request)",
        )

    # nama file: {tiket_id}.wav; jika satu tiket_id punya beberapa file -> {tiket_id}_{n}.wav
    per_tiket = Counter(r["tiket_id"] for r in rows)
    seen: dict = {}
    jobs = []
    for r in rows:
        t = r["tiket_id"] or ""
        seen[t] = seen.get(t, 0) + 1
        name = t if per_tiket[r["tiket_id"]] == 1 else f"{t}_{seen[t]}"
        jobs.append((r["tiket_id"], r["file_path"], name))

    with ThreadPoolExecutor(max_workers=RECORDING_WORKERS) as pool:
        results = list(pool.map(lambda j: _fetch_one(*j), jobs))

    succeeded = sum(1 for r in results if r["ok"])
    body = {
        "id": id, "total": len(results), "succeeded": succeeded,
        "failed": len(results) - succeeded, "recordings": results,
    }
    if succeeded == 0:  # semua gagal (mis. SCP/konfigurasi bermasalah): jangan lapor 200
        return JSONResponse(status_code=502, content=body)
    return body


@app.get("/ticket-recording/download/{filename}", response_class=FileResponse)
def download_ticket_recording(
    filename: str = Path(..., description="Nama file .wav dari wav_path, mis. T1.wav atau T2_1.wav"),
    _user: User = Depends(get_current_user),
):
    """Unduh satu .wav hasil POST /ticket-recording/{id}. 404 bila belum diambil atau sudah
    dihapus otomatis (panggil POST lagi)."""
    path = resolve_wav(filename)
    if path is None:
        raise HTTPException(status_code=404, detail="Rekaman tidak ditemukan atau sudah dihapus")
    return FileResponse(path, media_type="audio/wav", filename=filename,
                        headers={"Cache-Control": "no-store"})


@app.get("/tickets/{tiket_id}", response_model=Ticket)
def get_ticket_by_id(
    tiket_id: str = Path(..., description="Exact match kolom tiket_id"),
    db: Session = Depends(get_db),
    # current: User = Depends(get_current_user),
):
    sql = _BASE_SELECT + " WHERE tiket_id = :tiket_id LIMIT 1"
    row = db.execute(text(sql), {"tiket_id": tiket_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail=f"Ticket dengan tiket_id '{tiket_id}' tidak ditemukan")
    return Ticket(**row)


@app.get("/tickets", response_model=TicketList)
def search_tickets_by_id(
    id: str = Query(..., description="Substring untuk cari kolom id (case-insensitive)"),
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    # current: User = Depends(get_current_user),
):
    params = {"q": f"%{id}%", "limit": limit, "offset": offset}

    sql_items = _BASE_SELECT + """
    WHERE id ILIKE :q
    ORDER BY created_time DESC NULLS LAST
    LIMIT :limit OFFSET :offset
    """
    sql_count = "SELECT COUNT(1) AS cnt FROM dashboard.recording_tms_api WHERE id ILIKE :q"

    items = db.execute(text(sql_items), params).mappings().all()
    total = db.execute(text(sql_count), params).scalar_one()

    return TicketList(
        total=total,
        items=[Ticket(**m) for m in items]
    )


@app.get("/ticket-recording", response_model=TicketRecordingList)
def get_ticket_recordings(
    id: List[str] = Query(
        ..., min_length=1, max_length=100,
        description="id yang dicari (persis). Boleh diulang: ?id=A&id=B. "
                    "Satu id bisa punya banyak tiket_id; semua file_path-nya dikembalikan.",
    ),
    db: Session = Depends(get_db),
):
    ids = list(dict.fromkeys(i.strip() for i in id if i.strip()))  # unik, urutan tetap
    if not ids:
        raise HTTPException(status_code=422, detail="id tidak boleh kosong")

    stmt = text("""
        SELECT DISTINCT id, tiket_id, file_path
        FROM dashboard.recording_tms_api
        WHERE id IN :ids
          AND file_path IS NOT NULL AND file_path <> ''
        ORDER BY id, tiket_id
    """).bindparams(bindparam("ids", expanding=True))
    rows = db.execute(stmt, {"ids": ids}).mappings().all()

    grouped: dict = {i: [] for i in ids}  # id tanpa rekaman tetap muncul (list kosong)
    for r in rows:
        grouped[r["id"]].append({"tiket_id": r["tiket_id"], "file_path": r["file_path"]})

    return TicketRecordingList(
        total=len(rows),
        items=[{"id": i, "recordings": recs} for i, recs in grouped.items()],
    )


@app.post("/api/refresh")
def trigger_refresh(db: Session = Depends(get_db)):
    """
    Endpoint untuk memastikan data terbaru dari tickets-history.
    - Membersihkan cache koneksi database
    - Memaksa koneksi membaca data terbaru
    - Frontend bisa langsung fetch data setelah endpoint ini dipanggil
    """
    try:
        # Expire semua objek dalam session untuk memastikan data fresh
        db.expire_all()
        
        # Commit jika ada transaksi pending
        db.commit()
        
        # Query ringan untuk validasi koneksi aktif
        db.execute(text("SELECT 1")).scalar_one()
        
        # Opsional: ambil count terbaru untuk validasi
        latest_count = db.execute(
            text("SELECT COUNT(1) FROM dashboard.recording_tms_api")
        ).scalar_one()
        
        return {
            "message": "Refresh selesai. Data terbaru siap diambil.",
            "status": "success",
            "total_records": latest_count
        }
    except Exception as e:
        db.rollback()
        return {
            "message": "Refresh gagal",
            "status": "error",
            "error": str(e)
        }

# -------------------------------------------------
# QC RESULT LOG
# -------------------------------------------------
@app.get("/qc-result-logs")
def list_qc_result_logs(
    page: int = Query(1, ge=1, description=PAGE_DESC),
    limit: int = Query(50, ge=1, le=200, description="Jumlah data per halaman"),
    q: str = Query(None, description="Pencarian berdasarkan nama_file (case-insensitive)"),
    db: Session = Depends(get_db),
):
    """
    Menampilkan daftar QC result log dengan kolom:
    created_at, tanggal_data, nama_file, url_file
    """
    PAGE_SIZE = limit
    offset = (page - 1) * PAGE_SIZE

    where_clause = ""
    params: dict = {"limit": PAGE_SIZE, "offset": offset}

    if q:
        where_clause = "WHERE nama_file ILIKE :search"
        params["search"] = f"%{q}%"

    sql_items = f"""
    SELECT
        create_at,
        tanggal_data,
        nama_file,
        url_file
    FROM qc_tms.qc_result_log
    {where_clause}
    ORDER BY create_at DESC
    LIMIT :limit OFFSET :offset
    """

    sql_count = f"""
    SELECT COUNT(1)
    FROM qc_tms.qc_result_log
    {where_clause}
    """

    rows = db.execute(text(sql_items), params).mappings().all()
    total = db.execute(text(sql_count), params).scalar_one()
    total_pages = ceil(total / PAGE_SIZE) if total > 0 else 1

    items = [dict(row) for row in rows]

    return {
        "total": total,
        "total_pages": total_pages,
        "page": page,
        "limit": PAGE_SIZE,
        "items": items,
    }

@app.get("/health")
def health():
    return {"ok": True}
