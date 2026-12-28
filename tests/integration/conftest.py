"""Фикстуры интеграционных тестов: отдельная БД production_control_test,
откат транзакции на каждый тест, заглушки Redis/Celery/MinIO."""
from unittest.mock import MagicMock, patch

import asyncpg
import httpx
import pytest
import pytest_asyncio
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

import data.models  # noqa: F401  (регистрирует все модели в Base.metadata)
from core.cache.cache import RedisCache, get_cache
from core.config import settings
from core.database import Base, get_db
from core.rate_limit import limiter
from main import app

TEST_DB_NAME = "production_control_test"
TEST_DB_URL = (
    f"postgresql+asyncpg://{settings.DB_USER}:{settings.DB_PASSWORD}"
    f"@{settings.DB_HOST}:{settings.DB_PORT}/{TEST_DB_NAME}"
)


class FakeCache:
    """Кэш-заглушка: ничего не хранит (get -> None), без Redis."""

    cache_key = staticmethod(RedisCache.cache_key)

    async def get(self, key):
        return None

    async def set(self, key, value, ttl):
        return None

    async def delete(self, key):
        return None

    async def delete_many(self, *keys):
        return None

    async def delete_pattern(self, pattern):
        return None

    async def close(self):
        return None


async def _ensure_test_db() -> None:
    conn = await asyncpg.connect(
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        database="postgres",
    )
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB_NAME
        )
        if not exists:
            await conn.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await conn.close()


@pytest_asyncio.fixture(scope="session")
async def engine():
    await _ensure_test_db()
    eng = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def db_session(engine):
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()


@pytest.fixture
def celery_mocks():
    """Мокает .delay во всех местах вызова. Возвращает dict имя -> MagicMock."""
    targets = {
        "aggregate": "api.v1.routers.batches.aggregate_products_batch",
        "report": "api.v1.routers.batches.generate_batch_report",
        "import": "api.v1.routers.batches.import_batches_from_file",
        "export": "api.v1.routers.batches.export_batches_to_file",
        "webhook": "domen.services.webhook_service.send_webhook_delivery",
    }
    patchers = {k: patch(v) for k, v in targets.items()}
    mocks = {}
    for k, p in patchers.items():
        m = p.start()
        m.delay.return_value = MagicMock(id=f"task-{k}")
        mocks[k] = m
    minio_patch = patch("api.v1.routers.batches.get_minio_service")
    minio = minio_patch.start()
    minio.return_value.upload_file.return_value = "http://minio/imports/file.xlsx"
    mocks["minio"] = minio
    yield mocks
    minio_patch.stop()
    for p in patchers.values():
        p.stop()


@pytest.fixture(autouse=True)
def rate_limit_off():
    """Rate limiting выключен: тесты не ходят в Redis и не упираются в лимиты."""
    prev = limiter.enabled
    limiter.enabled = False
    yield
    limiter.enabled = prev


@pytest.fixture
def rate_limit_on(rate_limit_off):
    """Включает лимитер с in-memory хранилищем вместо Redis."""
    prev_storage, prev_strategy = limiter._storage, limiter._limiter
    limiter._storage = MemoryStorage()
    limiter._limiter = FixedWindowRateLimiter(limiter._storage)
    limiter.enabled = True
    yield
    limiter.enabled = False
    limiter._storage, limiter._limiter = prev_storage, prev_strategy


@pytest_asyncio.fixture
async def client(db_session, celery_mocks):
    fake = FakeCache()

    async def _get_db():
        yield db_session

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_cache] = lambda: fake
    # @cached берёт кэш напрямую через get_cache(), а не через DI
    with patch("core.cache.cache.get_cache", return_value=fake):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    app.dependency_overrides.clear()


def batch_payload(number: int = 1, date: str = "2025-01-15", wc: str = "WC1", **over):
    data = {
        "СтатусЗакрытия": False,
        "ПредставлениеЗаданияНаСмену": "Задание",
        "РабочийЦентр": "Центр 1",
        "Смена": "1",
        "Бригада": "Бригада А",
        "НомерПартии": number,
        "ДатаПартии": date,
        "Номенклатура": "Товар",
        "КодЕКН": "EKN1",
        "ИдентификаторРЦ": wc,
        "ДатаВремяНачалаСмены": "2025-01-15T08:00:00+00:00",
        "ДатаВремяОкончанияСмены": "2025-01-15T20:00:00+00:00",
    }
    data.update(over)
    return data


@pytest_asyncio.fixture
async def make_batch(client):
    async def _make(number: int = 1, date: str = "2025-01-15", **over) -> dict:
        r = await client.post("/api/v1/batches/", json=[batch_payload(number, date, **over)])
        assert r.status_code == 201, r.text
        return r.json()[0]

    return _make
