import hashlib
import hmac
import json

import pytest
from sqlalchemy import select

from data.models import WebhookDelivery
from tests.integration.conftest import batch_payload
from utils.hmac_utils import sign_payload, verify_signature

pytestmark = pytest.mark.integration

P = "/api/v1"


# ---------- health / root ----------
async def test_health(client, monkeypatch):
    from api.v1.schemas.health import DependencyCheck

    async def _up():
        return DependencyCheck(status="up")

    # Redis, MinIO и брокер в интеграционных тестах не поднимаются.
    monkeypatch.setattr("api.v1.routers.health.probe_redis", _up)
    monkeypatch.setattr("api.v1.routers.health.probe_minio", _up)
    monkeypatch.setattr("api.v1.routers.health.probe_broker", _up)
    r = await client.get(f"{P}/health/")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "healthy"
    assert body["checks"]["postgresql"]["status"] == "up"
    assert set(body["checks"]) == {"postgresql", "redis", "minio", "broker"}


async def test_root(client):
    r = await client.get("/")
    assert r.status_code == 200


# ---------- batches ----------
async def test_create_batch_and_get(client):
    r = await client.post(f"{P}/batches/", json=[batch_payload(1), batch_payload(2)])
    assert r.status_code == 201
    body = r.json()
    assert [b["batch_number"] for b in body] == [1, 2]
    g = await client.get(f"{P}/batches/{body[0]['id']}")
    assert g.status_code == 200
    assert g.json()["products"] == []


async def test_create_batch_duplicate_409(client, make_batch):
    await make_batch(5, "2025-02-01")
    r = await client.post(f"{P}/batches/", json=[batch_payload(5, "2025-02-01")])
    assert r.status_code == 409


async def test_create_batch_duplicate_within_request_409(client):
    r = await client.post(f"{P}/batches/", json=[batch_payload(7), batch_payload(7)])
    assert r.status_code == 409


async def test_create_batch_same_number_other_date_ok(client, make_batch):
    await make_batch(5, "2025-02-01")
    await make_batch(5, "2025-02-02")


async def test_create_batch_validation_422(client):
    bad = batch_payload(1)
    del bad["НомерПартии"]
    r = await client.post(f"{P}/batches/", json=[bad])
    assert r.status_code == 422


async def test_list_pagination(client, make_batch):
    for i in range(1, 6):
        await make_batch(i)
    r = await client.get(f"{P}/batches/", params={"limit": 2, "offset": 0})
    assert r.status_code == 200 and len(r.json()) == 2
    r2 = await client.get(f"{P}/batches/", params={"limit": 2, "offset": 4})
    assert len(r2.json()) == 1
    r3 = await client.get(f"{P}/batches/")
    assert r3.status_code == 200 and len(r3.json()) == 5


async def test_list_limit_100_ok(client):
    r = await client.get(f"{P}/batches/", params={"limit": 100})
    assert r.status_code == 200


async def test_list_limit_101_422(client):
    r = await client.get(f"{P}/batches/", params={"limit": 101})
    assert r.status_code == 422


async def test_list_filter_is_closed(client, make_batch):
    b = await make_batch(1)
    await make_batch(2)
    await client.patch(f"{P}/batches/{b['id']}", json={"is_closed": True})
    r = await client.get(f"{P}/batches/", params={"is_closed": True})
    assert [x["id"] for x in r.json()] == [b["id"]]


async def test_update_batch(client, make_batch):
    b = await make_batch(1)
    r = await client.patch(f"{P}/batches/{b['id']}", json={"is_closed": True})
    assert r.status_code == 200 and r.json()["is_closed"] is True


NOT_FOUND = 999999


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/batches/{id}", None),
        ("GET", "/batches/{id}/statistics", None),
        ("PATCH", "/batches/{id}", {"is_closed": True}),
        ("POST", "/batches/{id}/aggregate", {"unique_codes": ["a"]}),
        ("POST", "/batches/{id}/aggregate-async", {"unique_codes": ["a"]}),
        ("POST", "/batches/{id}/reports", {"format": "excel"}),
    ],
)
async def test_batch_routes_404(client, method, path, body):
    r = await client.request(method, P + path.format(id=NOT_FOUND), json=body)
    assert r.status_code == 404, r.text


# ---------- products / aggregate ----------
async def test_product_create_and_in_batch(client, make_batch):
    b = await make_batch(1)
    r = await client.post(f"{P}/products/", json={"batch_id": b["id"], "unique_code": "X1"})
    assert r.status_code == 201
    assert r.json()["unique_code"] == "X1" and r.json()["is_aggregated"] is False
    g = await client.get(f"{P}/batches/{b['id']}")
    assert [p["unique_code"] for p in g.json()["products"]] == ["X1"]


async def test_product_create_batch_404(client):
    r = await client.post(f"{P}/products/", json={"batch_id": NOT_FOUND, "unique_code": "X"})
    assert r.status_code == 404


async def test_product_create_duplicate_code_409(client, make_batch):
    b = await make_batch(1)
    body = {"batch_id": b["id"], "unique_code": "DUP"}
    assert (await client.post(f"{P}/products/", json=body)).status_code == 201
    assert (await client.post(f"{P}/products/", json=body)).status_code == 409


async def test_product_create_422(client):
    r = await client.post(f"{P}/products/", json={"batch_id": "x"})
    assert r.status_code == 422


async def test_aggregate_happy_and_errors(client, make_batch):
    b = await make_batch(1)
    for c in ("A", "B"):
        await client.post(f"{P}/products/", json={"batch_id": b["id"], "unique_code": c})
    r = await client.post(
        f"{P}/batches/{b['id']}/aggregate",
        json={"unique_codes": ["A", "A", "ZZZ"]},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3 and body["aggregated"] == 1 and body["failed"] == 2
    reasons = {e["code"]: e["reason"] for e in body["errors"]}
    assert reasons["ZZZ"] == "Product not found"
    assert reasons["A"] == "Duplicate code in request"
    r2 = await client.post(f"{P}/batches/{b['id']}/aggregate", json={"unique_codes": ["A", "B"]})
    body2 = r2.json()
    assert body2["aggregated"] == 1
    assert body2["errors"][0]["reason"] == "Product is already aggregated"


async def test_aggregate_unknown_codes_errors(client, make_batch):
    b = await make_batch(1)
    r = await client.post(f"{P}/batches/{b['id']}/aggregate", json={"unique_codes": ["ZZZ", "YYY"]})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2 and body["aggregated"] == 0 and body["failed"] == 2
    assert {e["reason"] for e in body["errors"]} == {"Product not found"}


async def test_aggregate_empty_codes(client, make_batch):
    b = await make_batch(1)
    r = await client.post(f"{P}/batches/{b['id']}/aggregate", json={"unique_codes": []})
    assert r.status_code == 200
    assert r.json()["total"] == 0


async def test_aggregate_over_100_codes_422(client, make_batch):
    b = await make_batch(1)
    r = await client.post(
        f"{P}/batches/{b['id']}/aggregate",
        json={"unique_codes": [str(i) for i in range(101)]},
    )
    assert r.status_code == 422


async def test_aggregate_other_batch_product_not_found(client, make_batch):
    b1 = await make_batch(1)
    b2 = await make_batch(2)
    await client.post(f"{P}/products/", json={"batch_id": b1["id"], "unique_code": "Q"})
    r = await client.post(f"{P}/batches/{b2['id']}/aggregate", json={"unique_codes": ["Q"]})
    assert r.json()["aggregated"] == 0


# ---------- async (202) endpoints ----------
async def test_aggregate_async_202(client, make_batch, celery_mocks):
    b = await make_batch(1)
    r = await client.post(f"{P}/batches/{b['id']}/aggregate-async", json={"unique_codes": ["a"]})
    assert r.status_code == 202
    assert r.json()["task_id"] == "task-aggregate"
    celery_mocks["aggregate"].delay.assert_called_once_with(b["id"], ["a"], None)


async def test_aggregate_async_passes_user_id(client, make_batch, celery_mocks):
    b = await make_batch(1)
    r = await client.post(
        f"{P}/batches/{b['id']}/aggregate-async",
        json={"unique_codes": ["a"], "user_id": 15},
    )
    assert r.status_code == 202
    celery_mocks["aggregate"].delay.assert_called_once_with(b["id"], ["a"], 15)


async def test_report_202(client, make_batch, celery_mocks):
    b = await make_batch(1)
    r = await client.post(f"{P}/batches/{b['id']}/reports", json={"format": "pdf"})
    assert r.status_code == 202 and r.json()["task_id"] == "task-report"
    celery_mocks["report"].delay.assert_called_once_with(b["id"], "pdf", None)


async def test_report_bad_format_422(client, make_batch):
    b = await make_batch(1)
    r = await client.post(f"{P}/batches/{b['id']}/reports", json={"format": "doc"})
    assert r.status_code == 422


async def test_export_202(client, celery_mocks):
    r = await client.post(f"{P}/batches/export", json={"format": "csv", "filters": {"shift": "1"}})
    assert r.status_code == 202 and r.json()["task_id"] == "task-export"
    celery_mocks["export"].delay.assert_called_once()


async def test_import_202(client, celery_mocks):
    r = await client.post(
        f"{P}/batches/import",
        files={"file": ("b.xlsx", b"data", "application/octet-stream")},
    )
    assert r.status_code == 202 and r.json()["task_id"] == "task-import"
    celery_mocks["minio"].return_value.upload_file.assert_called_once()
    celery_mocks["import"].delay.assert_called_once()
    assert celery_mocks["import"].delay.call_args.args[1] is None


async def test_import_passes_user_id(client, celery_mocks):
    r = await client.post(
        f"{P}/batches/import",
        data={"user_id": "7"},
        files={"file": ("b.xlsx", b"data", "application/octet-stream")},
    )
    assert r.status_code == 202
    assert celery_mocks["import"].delay.call_args.args[1] == 7


async def test_import_without_file_422(client):
    r = await client.post(f"{P}/batches/import")
    assert r.status_code == 422


# ---------- analytics ----------
async def test_dashboard_empty_no_zero_division(client):
    r = await client.get(f"{P}/analytics/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert body["summary"]["total_batches"] == 0
    assert body["summary"]["aggregation_rate"] == 0
    assert body["by_shift"] == {} or isinstance(body["by_shift"], dict)
    assert body["top_work_centers"] == []


async def test_dashboard_with_data(client, make_batch, db_session):
    from datetime import datetime, timezone

    from data.models import Product

    b = await make_batch(1)
    db_session.add_all(
        [
            Product(batch_id=b["id"], unique_code="A", is_aggregated=True, aggregated_at=datetime(2025, 1, 1, tzinfo=timezone.utc)),
            Product(batch_id=b["id"], unique_code="B", is_aggregated=False),
        ]
    )
    await db_session.flush()
    s = (await client.get(f"{P}/analytics/dashboard")).json()["summary"]
    assert s["total_batches"] == 1 and s["total_products"] == 2
    assert s["aggregated_products"] == 1 and s["aggregation_rate"] == 50.0


async def test_batch_statistics_empty_batch(client, make_batch):
    b = await make_batch(1)
    r = await client.get(f"{P}/batches/{b['id']}/statistics")
    assert r.status_code == 200
    body = r.json()
    assert body["production_stats"]["total_products"] == 0
    assert body["production_stats"]["aggregation_rate"] == 0


async def test_compare_batches_empty_products(client, make_batch):
    b1 = await make_batch(1)
    b2 = await make_batch(2)
    r = await client.post(f"{P}/analytics/compare-batches", json={"batch_ids": [b1["id"], b2["id"], b1["id"]]})
    assert r.status_code == 200
    body = r.json()
    assert len(body["comparison"]) == 2
    assert body["average"]["aggregation_rate"] == 0


async def test_compare_batches_404(client, make_batch):
    b = await make_batch(1)
    r = await client.post(f"{P}/analytics/compare-batches", json={"batch_ids": [b["id"], NOT_FOUND]})
    assert r.status_code == 404


async def test_compare_batches_validation(client):
    assert (await client.post(f"{P}/analytics/compare-batches", json={"batch_ids": []})).status_code == 422
    r = await client.post(f"{P}/analytics/compare-batches", json={"batch_ids": list(range(1, 102))})
    assert r.status_code == 422


# ---------- webhooks ----------
def wh(**over):
    d = {"url": "http://receiver.test/hook", "events": ["batch_created"], "secret_key": "s3cret"}
    d.update(over)
    return d


async def test_webhook_crud(client):
    r = await client.post(f"{P}/webhooks/", json=wh())
    assert r.status_code == 201
    sub = r.json()
    assert sub["is_active"] is True and "secret_key" not in sub

    lst = (await client.get(f"{P}/webhooks/")).json()
    assert lst["total"] == 1 and lst["items"][0]["id"] == sub["id"]

    u = await client.patch(f"{P}/webhooks/{sub['id']}", json={"is_active": False, "events": ["batch_closed"]})
    assert u.status_code == 200
    assert u.json()["is_active"] is False and u.json()["events"] == ["batch_closed"]

    d = await client.delete(f"{P}/webhooks/{sub['id']}")
    assert d.status_code == 204
    assert (await client.get(f"{P}/webhooks/")).json()["total"] == 0


async def test_webhook_404s(client):
    assert (await client.patch(f"{P}/webhooks/{NOT_FOUND}", json={"is_active": False})).status_code == 404
    assert (await client.delete(f"{P}/webhooks/{NOT_FOUND}")).status_code == 404
    assert (await client.get(f"{P}/webhooks/{NOT_FOUND}/deliveries")).status_code == 404


async def test_webhook_invalid_event_422(client):
    r = await client.post(f"{P}/webhooks/", json=wh(events=["nope"]))
    assert r.status_code == 422


async def test_webhook_list_limit_bounds(client):
    assert (await client.get(f"{P}/webhooks/", params={"limit": 1000})).status_code == 200
    assert (await client.get(f"{P}/webhooks/", params={"limit": 1001})).status_code == 422
    assert (await client.get(f"{P}/webhooks/", params={"limit": 0})).status_code == 422
    assert (await client.get(f"{P}/webhooks/", params={"offset": -1})).status_code == 422


async def test_webhook_deliveries_created_on_event(client, make_batch, celery_mocks, db_session):
    sub = (await client.post(f"{P}/webhooks/", json=wh())).json()
    await client.post(f"{P}/webhooks/", json=wh(events=["batch_closed"]))  # не подписан
    b = await make_batch(1)
    dl = (await client.get(f"{P}/webhooks/{sub['id']}/deliveries")).json()
    assert dl["total"] == 1
    assert dl["items"][0]["event_type"] == "batch_created"
    assert dl["items"][0]["status"] == "pending"
    celery_mocks["webhook"].delay.assert_called_once()
    assert b["id"]


async def test_webhook_inactive_gets_no_delivery(client, make_batch):
    sub = (await client.post(f"{P}/webhooks/", json=wh())).json()
    await client.patch(f"{P}/webhooks/{sub['id']}", json={"is_active": False})
    await make_batch(1)
    dl = (await client.get(f"{P}/webhooks/{sub['id']}/deliveries")).json()
    assert dl["total"] == 0


async def test_webhook_hmac_receiver_verification(client, make_batch, db_session):
    secret = "s3cret"
    await client.post(f"{P}/webhooks/", json=wh(secret_key=secret))
    await make_batch(1)
    delivery = (await db_session.scalars(select(WebhookDelivery))).one()

    # отправитель (как в tasks/webhooks.py)
    body = json.dumps(delivery.payload, sort_keys=True, separators=(",", ":")).encode()
    header = f"sha256={sign_payload(body, secret)}"

    # получатель: независимая проверка
    received_sig = header.removeprefix("sha256=")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert hmac.compare_digest(expected, received_sig)
    assert verify_signature(body, received_sig, secret)
    # неверный секрет / подмена тела не проходят
    assert not verify_signature(body, received_sig, "other")
    assert not verify_signature(body + b" ", received_sig, secret)


# ---------- tasks ----------
async def test_task_status_pending(client):
    from unittest.mock import MagicMock, patch

    with patch("api.v1.routers.tasks.AsyncResult", return_value=MagicMock(state="PENDING")):
        r = await client.get(f"{P}/tasks/unknown-id")
    assert r.status_code == 200
    assert r.json()["task_id"] == "unknown-id" and r.json()["status"] == "PENDING"
