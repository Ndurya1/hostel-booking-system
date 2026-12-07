import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.connection import SessionLocal
from app.errors import NoAvailabilityError, NotFoundError, PaymentInitiationError, ValidationFailed
from app.hostels.repository import HostelRepository
from app.payments.service import payment_service
from app.reservations.models import Reservation, ReservationStatus
from app.reservations.pricing import calculate_quote, count_nights
from app.reservations.repository import ReservationRepository
from app.reservations.schemas import ReservationCreate

logger = logging.getLogger(__name__)


def is_exclusion_violation(exc: IntegrityError) -> bool:
    """True when Postgres rejected the insert via the no_double_booking constraint (SQLSTATE 23P01)."""
    return getattr(exc.orig, "sqlstate", None) == "23P01" or "no_double_booking" in str(exc.orig)


class ReservationService:
    async def check_availability(
        self, db: AsyncSession, hostel_id: UUID, check_in: date, check_out: date,
        room_type_id: UUID | None = None,
    ) -> list[dict]:
        nights = count_nights(check_in, check_out)
        hostels = HostelRepository(db)
        hostel = await hostels.get_hostel(hostel_id)
        if hostel is None:
            raise NotFoundError("Hostel not found")

        room_types = await hostels.list_room_types(hostel_id)
        if room_type_id is not None:
            room_types = [rt for rt in room_types if rt.id == room_type_id]

        repo = ReservationRepository(db)
        await repo.expire_stale()
        await db.commit()

        out = []
        for rt in room_types:
            rooms = await repo.available_room_ids(hostel_id, rt.id, check_in, check_out)
            out.append({
                "room_type_id": rt.id,
                "room_type_name": rt.name,
                "capacity": rt.capacity,
                "check_in": check_in,
                "check_out": check_out,
                "nights": nights,
                "price_per_night": rt.price_per_night,
                "total_amount": calculate_quote(rt.price_per_night, check_in, check_out),
                "currency": hostel.currency,
                "rooms_available": len(rooms),
            })
        return out

    async def create_reservation(self, db: AsyncSession, data: ReservationCreate) -> tuple[Reservation, str]:
        """Check availability -> price on server -> PENDING hold -> start payment."""
        if data.check_in < date.today():
            raise ValidationFailed("check_in cannot be in the past")

        hostels = HostelRepository(db)
        repo = ReservationRepository(db)

        hostel = await hostels.get_hostel(data.hostel_id)
        if hostel is None:
            raise NotFoundError("Hostel not found")
        room_type = await hostels.get_room_type(data.room_type_id)
        if room_type is None or room_type.hostel_id != hostel.id:
            raise ValidationFailed("room_type_id does not belong to this hostel")

        # The price is decided here, never by the client.
        amount = calculate_quote(room_type.price_per_night, data.check_in, data.check_out)

        # Free any holds that already timed out so they don't block this guest.
        await repo.expire_stale()

        now = datetime.now(timezone.utc)
        reservation: Reservation | None = None
        candidates = await repo.available_room_ids(hostel.id, room_type.id, data.check_in, data.check_out)
        for room_id in candidates:
            attempt = Reservation(
                hostel_id=hostel.id,
                room_id=room_id,
                customer_name=data.customer_name,
                customer_phone=data.customer_phone,
                customer_email=data.customer_email,
                check_in=data.check_in,
                check_out=data.check_out,
                status=ReservationStatus.PENDING,
                quoted_amount=amount,
                currency=hostel.currency,
                expires_at=now + timedelta(minutes=settings.reservation_hold_minutes),
            )
            try:
                # SAVEPOINT: a lost race rolls back only this insert, then we try the next room.
                async with db.begin_nested():
                    db.add(attempt)
                    await db.flush()
                reservation = attempt
                break
            except IntegrityError as exc:
                if not is_exclusion_violation(exc):
                    raise
                logger.info("Room %s was taken by a concurrent request, trying next", room_id)

        if reservation is None:
            await db.commit()  # keep the expiry sweep
            raise NoAvailabilityError("No rooms of that type are available for those dates")

        await db.commit()  # the hold is now durable and visible to everyone
        await db.refresh(reservation)

        try:
            checkout_request_id = await payment_service.initiate_reservation_payment(
                db=db,
                reservation_id=reservation.id,
                phone_number=data.customer_phone,
                amount=int(amount),
                account_reference=str(reservation.id)[:8],  # Daraja: max 12 chars
                transaction_desc="Hostel stay",
            )
        except PaymentInitiationError:
            await repo.mark_if_pending(reservation.id, ReservationStatus.FAILED)  # free the dates
            await db.commit()
            raise

        return reservation, checkout_request_id

    async def get_reservation(self, db: AsyncSession, reservation_id: UUID) -> Reservation:
        reservation = await ReservationRepository(db).get(reservation_id)
        if reservation is None:
            raise NotFoundError("Reservation not found")
        return reservation

    async def expire_stale(self, db: AsyncSession) -> int:
        count = await ReservationRepository(db).expire_stale()
        await db.commit()
        return count


reservation_service = ReservationService()


async def run_expiry_loop(interval_seconds: int = 60) -> None:
    """Background sweeper started from main.py's lifespan."""
    while True:
        try:
            async with SessionLocal() as db:
                expired = await reservation_service.expire_stale(db)
                if expired:
                    logger.info("Expired %s stale reservation(s)", expired)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Reservation expiry sweep failed")
        await asyncio.sleep(interval_seconds)
