from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import DomainError, NotFoundError, ValidationFailed
from app.hostels.repository import HostelRepository
from app.hostels.schemas import HostelCreate, RoomCreate, RoomTypeCreate


class ConflictError(DomainError):
    status_code = 409


class HostelService:
    async def create_hostel(self, db: AsyncSession, data: HostelCreate):
        return await HostelRepository(db).create_hostel(**data.model_dump())

    async def get_hostel(self, db: AsyncSession, hostel_id: UUID):
        hostel = await HostelRepository(db).get_hostel(hostel_id)
        if hostel is None:
            raise NotFoundError("Hostel not found")
        return hostel

    async def add_room_type(self, db: AsyncSession, hostel_id: UUID, data: RoomTypeCreate):
        await self.get_hostel(db, hostel_id)
        try:
            return await HostelRepository(db).create_room_type(hostel_id, **data.model_dump())
        except IntegrityError:
            await db.rollback()
            raise ConflictError("A room type with that name already exists in this hostel")

    async def add_room(self, db: AsyncSession, hostel_id: UUID, data: RoomCreate):
        await self.get_hostel(db, hostel_id)
        repo = HostelRepository(db)
        room_type = await repo.get_room_type(data.room_type_id)
        if room_type is None or room_type.hostel_id != hostel_id:
            raise ValidationFailed("room_type_id does not belong to this hostel")
        try:
            return await repo.create_room(hostel_id, data.room_type_id, data.label)
        except IntegrityError:
            await db.rollback()
            raise ConflictError("A room with that label already exists in this hostel")


hostel_service = HostelService()
