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

class TicketList(BaseModel):
    total: int
    items: List[Ticket]


# class StatusQueueItem(BaseModel):
#     tiket_id: str | None = None
#     file_path: str | None = None
#     julian_mis_date: str | None = None
#     mis_date: str | None = None
#     id: str
#     prospect_id: str | None = None
#     customer_id: str | None = None
#     cust_name: str | None = None
#     campaign: str | None = None
#     agent_id: str | None = None
#     status: int | None = None
#     created_by: str | None = None
#     created_time: datetime | None = None
#     created_date: date | None = None
#     recording_customer_id: str | None = None
#     recording_created_time: datetime | None = None
#     a_number: str | None = None
#     context: str | None = None
#     source_api: str | None = None
#     load_date: date | None = None
#     status_data: str | None = None
#     error_message: str | None = None
#     inserted_at: datetime | None = None
#     processed_at: datetime | None = None


# class StatusQueueList(BaseModel):
#     total: int
#     items: list[StatusQueueItem]
