from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.hostels.models import Hostel, Room, RoomType


class HostelRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_hostel(self, **fields) -> Hostel:
        hostel = Hostel(**fields)
        self.db.add(hostel)
        await self.db.commit()
        await self.db.refresh(hostel)
        return hostel

    async def list_hostels(self) -> list[Hostel]:
        result = await self.db.execute(select(Hostel).order_by(Hostel.name))
        return list(result.scalars())

    async def get_hostel(self, hostel_id: UUID) -> Hostel | None:
        return await self.db.get(Hostel, hostel_id)

    async def create_room_type(self, hostel_id: UUID, **fields) -> RoomType:
        room_type = RoomType(hostel_id=hostel_id, **fields)
        self.db.add(room_type)
        await self.db.commit()
        await self.db.refresh(room_type)
        return room_type

    async def get_room_type(self, room_type_id: UUID) -> RoomType | None:
        return await self.db.get(RoomType, room_type_id)

    async def list_room_types(self, hostel_id: UUID) -> list[RoomType]:
        result = await self.db.execute(
            select(RoomType).where(RoomType.hostel_id == hostel_id).order_by(RoomType.name)
        )
        return list(result.scalars())

    async def create_room(self, hostel_id: UUID, room_type_id: UUID, label: str) -> Room:
        room = Room(hostel_id=hostel_id, room_type_id=room_type_id, label=label)
        self.db.add(room)
        await self.db.commit()
        await self.db.refresh(room)
        return room
