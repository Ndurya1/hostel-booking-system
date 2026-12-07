from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_db
from app.hostels.repository import HostelRepository
from app.hostels.schemas import (
    AvailabilityOut, HostelCreate, HostelOut, RoomCreate, RoomOut, RoomTypeCreate, RoomTypeOut,
)
from app.hostels.service import hostel_service
from app.reservations.service import reservation_service

router = APIRouter()


@router.post("", response_model=HostelOut, status_code=201)
async def create_hostel(body: HostelCreate, db: AsyncSession = Depends(get_db)):
    return await hostel_service.create_hostel(db, body)


@router.get("", response_model=list[HostelOut])
async def list_hostels(db: AsyncSession = Depends(get_db)):
    return await HostelRepository(db).list_hostels()


@router.get("/{hostel_id}", response_model=HostelOut)
async def get_hostel(hostel_id: UUID, db: AsyncSession = Depends(get_db)):
    return await hostel_service.get_hostel(db, hostel_id)


@router.post("/{hostel_id}/room-types", response_model=RoomTypeOut, status_code=201)
async def add_room_type(hostel_id: UUID, body: RoomTypeCreate, db: AsyncSession = Depends(get_db)):
    return await hostel_service.add_room_type(db, hostel_id, body)


@router.post("/{hostel_id}/rooms", response_model=RoomOut, status_code=201)
async def add_room(hostel_id: UUID, body: RoomCreate, db: AsyncSession = Depends(get_db)):
    return await hostel_service.add_room(db, hostel_id, body)


@router.get("/{hostel_id}/availability", response_model=list[AvailabilityOut])
async def availability(
    hostel_id: UUID, check_in: date, check_out: date,
    room_type_id: UUID | None = None, db: AsyncSession = Depends(get_db),
):
    return await reservation_service.check_availability(db, hostel_id, check_in, check_out, room_type_id)
