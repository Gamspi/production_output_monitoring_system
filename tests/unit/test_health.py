from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI

from api.dependencies import get_db
from api.v1.health_probes import probe_broker, probe_minio, probe_postgres, probe_redis
from api.v1.routers.health import router
from api.v1.schemas.health import DependencyCheck
from core.config import settings


def _app(session):
    application = FastAPI()
    application.include_router(router, prefix="/api/v1")

    async def _get_db():
        yield session

    application.dependency_overrides[get_db] = _get_db
    return application


def _up():
    return DependencyCheck(status="up")


def _down(detail: str):
    return DependencyCheck(status="down", detail=detail)


@pytest.fixture
def session():
    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock())
    return db


@pytest.mark.asyncio
async def test_probe_postgres_up(session):
    result = await probe_postgres(session)
    assert result.status == "up"
    assert result.detail is None


@pytest.mark.asyncio
async def test_probe_postgres_down(session):
    session.execute = AsyncMock(side_effect=ConnectionError("db down"))
    result = await probe_postgres(session)
    assert result.status == "down"
    assert result.detail == "ConnectionError"


@pytest.mark.asyncio
async def test_probe_redis_down_does_not_include_url(monkeypatch):
    class Client:
        async def ping(self):
            raise ConnectionError(settings.REDIS_URL)

        async def aclose(self):
            return None

    monkeypatch.setattr("api.v1.health_probes.from_url", lambda *a, **k: Client())
    result = await probe_redis()
    assert result.status == "down"
    assert result.detail == "cache:ConnectionError"
    assert "redis://" not in (result.detail or "")


@pytest.mark.asyncio
async def test_probe_minio_down(monkeypatch):
    class BadMinio:
        def __init__(self, *args, **kwargs):
            pass

        def list_buckets(self):
            raise OSError("minio down")

    monkeypatch.setattr("api.v1.health_probes.Minio", BadMinio)
    result = await probe_minio()
    assert result.status == "down"
    assert result.detail == "OSError"


@pytest.mark.asyncio
async def test_probe_broker_down(monkeypatch):
    class BadConnection:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def connect(self):
            raise ConnectionError("broker down")

    monkeypatch.setattr("api.v1.health_probes.Connection", BadConnection)
    result = await probe_broker()
    assert result.status == "down"
    assert result.detail == "ConnectionError"


@pytest.mark.asyncio
async def test_health_all_up(session, monkeypatch):
    monkeypatch.setattr("api.v1.routers.health.probe_redis", AsyncMock(return_value=_up()))
    monkeypatch.setattr("api.v1.routers.health.probe_minio", AsyncMock(return_value=_up()))
    monkeypatch.setattr("api.v1.routers.health.probe_broker", AsyncMock(return_value=_up()))
    transport = httpx.ASGITransport(app=_app(session))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert set(body["checks"]) == {"postgresql", "redis", "minio", "broker"}
    assert all(item["status"] == "up" for item in body["checks"].values())


@pytest.mark.asyncio
async def test_health_postgres_down_is_not_healthy(monkeypatch):
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=ConnectionError("db down"))
    monkeypatch.setattr("api.v1.routers.health.probe_redis", AsyncMock(return_value=_up()))
    monkeypatch.setattr("api.v1.routers.health.probe_minio", AsyncMock(return_value=_up()))
    monkeypatch.setattr("api.v1.routers.health.probe_broker", AsyncMock(return_value=_up()))
    transport = httpx.ASGITransport(app=_app(session))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health/")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unhealthy"
    assert body["checks"]["postgresql"] == {"status": "down", "detail": "ConnectionError"}
    assert body["checks"]["redis"]["status"] == "up"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "probe_name",
    ["probe_redis", "probe_minio", "probe_broker"],
)
async def test_health_dependency_down_is_not_healthy(session, monkeypatch, probe_name):
    for name in ("probe_redis", "probe_minio", "probe_broker"):
        value = _down(name) if name == probe_name else _up()
        monkeypatch.setattr(
            f"api.v1.routers.health.{name}", AsyncMock(return_value=value)
        )
    transport = httpx.ASGITransport(app=_app(session))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health/")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unhealthy"
    failed = probe_name.removeprefix("probe_")
    assert body["checks"][failed]["status"] == "down"
