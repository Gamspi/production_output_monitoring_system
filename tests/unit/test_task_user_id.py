from unittest.mock import MagicMock

import httpx
import pytest

from api.dependencies import get_batch_service
from core.rate_limit import limiter
from main import app


class _Task:
    id = "task-1"


@pytest.mark.asyncio
async def test_aggregate_async_passes_user_id(monkeypatch):
    seen = {}

    def delay(batch_id, codes, user_id=None):
        seen["args"] = (batch_id, codes, user_id)
        return _Task()

    monkeypatch.setattr("api.v1.routers.batches.aggregate_products_batch.delay", delay)

    class Service:
        async def ensure_batch_exists(self, batch_id):
            return None

    app.dependency_overrides[get_batch_service] = lambda: Service()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/batches/3/aggregate-async",
                json={"unique_codes": ["a"], "user_id": 15},
            )
    finally:
        app.dependency_overrides.pop(get_batch_service, None)

    assert response.status_code == 202, response.text
    assert seen["args"] == (3, ["a"], 15)


@pytest.mark.asyncio
async def test_import_passes_user_id(monkeypatch):
    seen = {}

    def delay(file_url, user_id=None):
        seen["args"] = (file_url, user_id)
        return _Task()

    monkeypatch.setattr("api.v1.routers.batches.import_batches_from_file.delay", delay)
    minio = MagicMock()
    minio.upload_file.return_value = "http://minio/imports/f.xlsx"
    monkeypatch.setattr("api.v1.routers.batches.get_minio_service", lambda: minio)
    previous = limiter.enabled
    limiter.enabled = False
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/batches/import",
                data={"user_id": "7"},
                files={"file": ("b.xlsx", b"data")},
            )
    finally:
        limiter.enabled = previous

    assert response.status_code == 202, response.text
    assert seen["args"][1] == 7
    assert seen["args"][0] == "http://minio/imports/f.xlsx"
