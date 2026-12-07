from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.reservations.models import Reservation, ReservationStatus


class ReservationRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def available_room_ids(self, hostel_id, room_type_id, check_in, check_out) -> list[UUID]:
        """Active rooms of this type with no PENDING/CONFIRMED reservation overlapping [check_in, check_out)."""
        result = await self.db.execute(
            text(
                """
                SELECT r.id FROM rooms r
                WHERE r.hostel_id = :hostel_id
                  AND r.room_type_id = :room_type_id
                  AND r.is_active
                  AND NOT EXISTS (
                      SELECT 1 FROM reservations x
                      WHERE x.room_id = r.id
                        AND x.status IN ('PENDING', 'CONFIRMED')
                        AND x.stay && daterange(CAST(:check_in AS date), CAST(:check_out AS date), '[)')
                  )
                ORDER BY r.label
                """
            ),
            {
                "hostel_id": hostel_id,
                "room_type_id": room_type_id,
                "check_in": check_in,
                "check_out": check_out,
            },
        )
        return [row[0] for row in result]

    async def get(self, reservation_id: UUID) -> Reservation | None:
        return await self.db.get(Reservation, reservation_id)

    async def mark_if_pending(self, reservation_id: UUID, new_status: ReservationStatus) -> bool:
        """Atomic PENDING -> new_status. Returns False if it was no longer PENDING.

        The `status = 'PENDING'` guard is what makes duplicate callbacks and
        late payments harmless: only the first transition wins.
        """
        result = await self.db.execute(
            update(Reservation)
            .where(Reservation.id == reservation_id, Reservation.status == ReservationStatus.PENDING)
            .values(status=new_status, updated_at=datetime.now(timezone.utc))
        )
        return result.rowcount == 1

    async def expire_stale(self, now: datetime | None = None) -> int:
        now = now or datetime.now(timezone.utc)
        result = await self.db.execute(
            update(Reservation)
            .where(Reservation.status == ReservationStatus.PENDING, Reservation.expires_at < now)
            .values(status=ReservationStatus.EXPIRED, updated_at=now)
        )
        return result.rowcount
