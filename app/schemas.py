from typing import Optional, List
from pydantic import BaseModel
from datetime import datetime, date

class LoginRequest(BaseModel):
    nip: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int

class MeResponse(BaseModel):
    nip: str
    name: str
# Tickets
class Ticket(BaseModel):
    julian_mis_date: Optional[int] = None
    id: str
    tiket_id: Optional[str] = None
    file_path: Optional[str] = None
    campaign: Optional[str] = None
    agent_id: Optional[str] = None
    status: Optional[str] = None
    created_by: Optional[str] = None
    created_time: Optional[datetime] = None  # ubah ke str jika di DB berupa text
    a_number: Optional[str] = None
    context: Optional[str] = None

class Recording(BaseModel):
    tiket_id: Optional[str] = None
    file_path: str

class TicketRecordings(BaseModel):
    id: str
    recordings: List[Recording]

class TicketRecordingList(BaseModel):
    total: int  # jumlah file_path seluruhnya
    items: List[TicketRecordings]

class RecordingFile(BaseModel):
    tiket_id: Optional[str] = None
    file_path: str
    ok: bool
    wav_path: Optional[str] = None   # lokasi .wav di RECORDING_OUT_DIR bila ok
    error: Optional[str] = None      # kode error bila gagal (mis. scp_failed)
    detail: Optional[str] = None

class TicketRecordingFetch(BaseModel):
    id: str
    total: int
    succeeded: int
    failed: int
    recordings: List[RecordingFile]

class TicketList(BaseModel):
    total: int
    items: List[Ticket]
