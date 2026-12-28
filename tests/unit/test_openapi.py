import httpx
import pytest

from pydantic import ValidationError

from api.dependencies import get_batch_service
from api.v1.schemas.batches import BatchAggregate, BatchAggregateAsync, BatchCreate
from core.rate_limit import limiter
from main import app

RUSSIAN_BATCH = {
    "СтатусЗакрытия": False,
    "ПредставлениеЗаданияНаСмену": "Задание",
    "РабочийЦентр": "Центр 1",
    "Смена": "1",
    "Бригада": "Бригада А",
    "НомерПартии": 1,
    "ДатаПартии": "2025-01-15",
    "Номенклатура": "Товар",
    "КодЕКН": "EKN1",
    "ИдентификаторРЦ": "WC1",
    "ДатаВремяНачалаСмены": "2025-01-15T08:00:00+00:00",
    "ДатаВремяОкончанияСмены": "2025-01-15T20:00:00+00:00",
}


def _responses(path: str, method: str) -> dict:
    return app.openapi()["paths"][path][method]["responses"]


def test_batch_create_schema_uses_russian_aliases():
    schema = app.openapi()["components"]["schemas"]["BatchCreate"]
    assert set(schema["properties"]) == set(RUSSIAN_BATCH)
    assert set(schema["required"]) == set(RUSSIAN_BATCH)
    parsed = BatchCreate.model_validate(RUSSIAN_BATCH)
    assert parsed.batch_number == 1
    assert parsed.work_center_identifier == "WC1"


@pytest.mark.asyncio
async def test_try_it_out_sends_russian_aliases():
    """Тело, которое Swagger соберёт из схемы BatchCreate, принимается API."""

    class FakeBatchService:
        async def create_batches(self, batches):
            assert len(batches) == 1
            assert batches[0].batch_number == 1
            return []

    app.dependency_overrides[get_batch_service] = lambda: FakeBatchService()
    previous = limiter.enabled
    limiter.enabled = False
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/v1/batches/", json=[RUSSIAN_BATCH])
    finally:
        limiter.enabled = previous
        app.dependency_overrides.pop(get_batch_service, None)

    assert response.status_code == 201, response.text
    assert response.json() == []


def test_openapi_documents_real_202_404_409():
    create = _responses("/api/v1/batches/", "post")
    assert {"201", "409", "422"} <= set(create)
    assert "202" not in create
    assert "404" not in create

    assert "404" in _responses("/api/v1/batches/{batch_id}", "get")
    assert "404" in _responses("/api/v1/batches/{batch_id}/statistics", "get")
    assert "404" in _responses("/api/v1/batches/{batch_id}", "patch")
    assert "404" in _responses("/api/v1/batches/{batch_id}/aggregate", "post")

    aggregate_async = _responses("/api/v1/batches/{batch_id}/aggregate-async", "post")
    assert {"202", "404"} <= set(aggregate_async)
    assert "TaskAccepted" in str(aggregate_async["202"])

    reports = _responses("/api/v1/batches/{batch_id}/reports", "post")
    assert {"202", "404"} <= set(reports)

    imported = _responses("/api/v1/batches/import", "post")
    exported = _responses("/api/v1/batches/export", "post")
    assert "202" in imported and "404" not in imported and "409" not in imported
    assert "202" in exported and "404" not in exported and "409" not in exported

    product = _responses("/api/v1/products/", "post")
    assert {"201", "404", "409"} <= set(product)

    assert "404" in _responses("/api/v1/webhooks/{webhook_id}/deliveries", "get")
    assert "404" in _responses("/api/v1/webhooks/{subscription_id}", "patch")
    assert "404" in _responses("/api/v1/webhooks/{subscription_id}", "delete")
    assert "202" not in _responses("/api/v1/webhooks/", "post")

    assert "404" in _responses("/api/v1/analytics/compare-batches", "post")
    assert "404" not in _responses("/api/v1/analytics/dashboard", "get")
    assert "404" not in _responses("/api/v1/tasks/{task_id}", "get")

    missing = _responses("/api/v1/batches/{batch_id}", "get")["404"]
    assert "ErrorDetail" in str(missing)


def test_aggregate_schemas_length_limits():
    codes_101 = [f"c{i}" for i in range(101)]
    with pytest.raises(ValidationError):
        BatchAggregate(unique_codes=codes_101)
    parsed_async = BatchAggregateAsync(unique_codes=codes_101)
    assert len(parsed_async.unique_codes) == 101
