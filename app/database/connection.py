# app/database/connection.py

from sqlalchemy.ext.asyncio import (
    create_async_engine,
    async_sessionmaker,
    AsyncSession,
)

from app.config import settings


engine = create_async_engine(
    settings.database_url,
    echo=settings.sql_echo,  # set SQL_ECHO=true in .env to see queries
)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db():
    async with SessionLocal() as session:
        yield session