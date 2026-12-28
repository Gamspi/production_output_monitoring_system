from datetime import date, datetime, timezone
from types import SimpleNamespace

from domen.mappers.batch_mapper import BatchMapper
from domen.mappers.product_mapper import ProductMapper
from domen.mappers.webhook_mapper import WebhookMapper

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def product(id=1, code="c", agg=False, at=None):
    return SimpleNamespace(id=id, unique_code=code, is_aggregated=agg, aggregated_at=at)


def test_product_mapper():
    p = ProductMapper.to_show_product(product(agg=True, at=NOW))
    assert p.is_aggregated and p.aggregated_at == NOW


def test_batch_with_products_empty():
    b = SimpleNamespace(id=1, is_closed=False, batch_number=2,
                        batch_date=date(2026, 1, 1), products=[])
    assert BatchMapper.to_show_batch_with_products(b).products == []


def test_batch_with_products_maps_all():
    b = SimpleNamespace(id=1, is_closed=True, batch_number=2,
                        batch_date=date(2026, 1, 1),
                        products=[product(1, "a"), product(2, "b")])
    r = BatchMapper.to_show_batch_with_products(b)
    assert [p.unique_code for p in r.products] == ["a", "b"]


def test_aggregate_result_counts():
    errs = [BatchMapper.to_show_aggregate_error("x", "r")]
    r = BatchMapper.to_show_aggregate(total=3, errors=errs, aggregated=2)
    assert (r.total, r.aggregated, r.failed) == (3, 2, 1)
    assert r.success is True
    assert r.errors[0].code == "x"


def test_aggregate_result_empty():
    r = BatchMapper.to_show_aggregate(total=0, errors=[], aggregated=0)
    assert r.failed == 0 and r.errors == []


def test_webhook_mappers():
    sub = SimpleNamespace(id=1, url="http://x", events=["batch_created"],
                          is_active=True, created_at=NOW)
    s = WebhookMapper.to_show_subscription(sub)
    assert s.events == ["batch_created"] and s.is_active
    d = SimpleNamespace(id=1, event_type="e", status="failed", attempts=3,
                        response_status=None, created_at=NOW, delivered_at=None,
                        error_message="HTTP 500")
    r = WebhookMapper.to_show_delivery(d)
    assert r.response_status is None and r.error_message == "HTTP 500"
