from contextlib import contextmanager
from typing import AsyncGenerator, Generator

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from core.config import settings


class Base(DeclarativeBase):
    pass


async_engine = create_async_engine(
    settings.ASYNC_DATABASE_URL,
    pool_size=settings.DATABASE_POOL_SIZE,
    echo=settings.DEBUG,

)

sync_engine = create_engine(
    settings.SYNC_DATABASE_URL,
    pool_size=settings.DATABASE_POOL_SIZE,
    echo=settings.DEBUG,
)

async_session_maker = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

sync_session_maker = sessionmaker(
    bind=sync_engine,
    class_=Session,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI-зависимость: выдать async-сессию БД на время запроса."""
    async with async_session_maker() as session:
        yield session


@contextmanager
def get_sync_db() -> Generator[Session, None, None]:
    """Sync-сессия БД для Celery-задач."""
    with sync_session_maker() as session:
        yield session


async def dispose_engine() -> None:
    """Закрыть все соединения с БД."""
    await async_engine.dispose()
    sync_engine.dispose()
