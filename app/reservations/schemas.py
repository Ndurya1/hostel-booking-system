from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ReservationCreate(BaseModel):
    hostel_id: UUID
    room_type_id: UUID
    check_in: date
    check_out: date
    customer_name: str = Field(min_length=1, max_length=120)
    # Daraja format: 2547XXXXXXXX or 2541XXXXXXXX (no +, no leading 0)
    customer_phone: str = Field(pattern=r"^254[17]\d{8}$")
    customer_email: str | None = Field(default=None, max_length=255)
    # NOTE: there is deliberately NO amount field. The server prices the stay.


class ReservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    hostel_id: UUID
    room_id: UUID
    customer_name: str
    customer_phone: str
    check_in: date
    check_out: date
    status: str
    quoted_amount: Decimal
    currency: str
    expires_at: datetime | None
    created_at: datetime


class ReservationCreated(BaseModel):
    reservation: ReservationOut
    checkout_request_id: str
    message: str = "STK push sent. Enter your M-Pesa PIN to confirm the booking."
