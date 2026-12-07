from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_db
from app.reservations.schemas import ReservationCreate, ReservationCreated, ReservationOut
from app.reservations.service import reservation_service

router = APIRouter()


@router.post("", response_model=ReservationCreated, status_code=201)
async def create_reservation(body: ReservationCreate, db: AsyncSession = Depends(get_db)):
    reservation, checkout_request_id = await reservation_service.create_reservation(db, body)
    return ReservationCreated(
        reservation=ReservationOut.model_validate(reservation),
        checkout_request_id=checkout_request_id,
    )


@router.get("/{reservation_id}", response_model=ReservationOut)
async def get_reservation(reservation_id: UUID, db: AsyncSession = Depends(get_db)):
    """The client polls this after the STK push until status is CONFIRMED / FAILED / EXPIRED."""
    return await reservation_service.get_reservation(db, reservation_id)
