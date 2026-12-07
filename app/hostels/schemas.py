from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class HostelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    address: str | None = None
    city: str | None = None
    currency: str = Field(default="KES", min_length=3, max_length=3)


class HostelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    address: str | None
    city: str | None
    currency: str


class RoomTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    capacity: int = Field(default=1, gt=0)
    price_per_night: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class RoomTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    hostel_id: UUID
    name: str
    capacity: int
    price_per_night: Decimal


class RoomCreate(BaseModel):
    room_type_id: UUID
    label: str = Field(min_length=1, max_length=50)


class RoomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    hostel_id: UUID
    room_type_id: UUID
    label: str
    is_active: bool


class AvailabilityOut(BaseModel):
    room_type_id: UUID
    room_type_name: str
    capacity: int
    check_in: date
    check_out: date
    nights: int
    price_per_night: Decimal
    total_amount: Decimal
    currency: str
    rooms_available: int
