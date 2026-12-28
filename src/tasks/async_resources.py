from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core.cache.cache import RedisCache
from core.config import settings


@dataclass(frozen=True)
class TaskResources:
    session_maker: async_sessionmaker[AsyncSession]
    cache: RedisCache


@asynccontextmanager
async def task_resources() -> AsyncIterator[TaskResources]:
    """
    Свежие async-ресурсы для одного запуска Celery-задачи.

    Каждая задача идёт через asyncio.run (новый event loop), а соединения
    глобальных async_session_maker/async_engine и lru-кэшированного get_cache()
    привязаны к первому loop. Поэтому в задачах глобалы не используем:
    NullPool + новый RedisCache, закрываются при выходе.
    """
    engine = create_async_engine(settings.ASYNC_DATABASE_URL, poolclass=NullPool)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    cache = RedisCache(settings.REDIS_URL)
    try:
        yield TaskResources(session_maker=session_maker, cache=cache)
    finally:
        await engine.dispose()
        await cache.close()
