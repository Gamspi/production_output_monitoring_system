from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy.exc import DBAPIError

from tasks import aggregation
from tasks.aggregation import aggregate_products_batch


def _p(code, agg=False):
    return SimpleNamespace(unique_code=code, is_aggregated=agg, aggregated_at=None)


@pytest.fixture
def emit():
    async def fake(*a, **k):
        fake.calls.append((a, k))

    fake.calls = []
    with patch.object(aggregation, "_emit_product_aggregated", fake):
        yield fake


def test_batch_not_found(patch_db, session, emit):
    patch_db("tasks.aggregation")
    session.get.return_value = None
    res = aggregate_products_batch.delay(1, ["a"]).get()
    assert res["success"] is False
    assert emit.calls == []


def test_mixed_results(patch_db, session, emit):
    patch_db("tasks.aggregation")
    session.get.return_value = SimpleNamespace(batch_number=10)
    ok, done = _p("a"), _p("b", True)
    session.scalars.return_value = [ok, done]
    res = aggregate_products_batch.delay(1, ["a", "a", "b", "c"]).get()
    assert res["total"] == 4 and res["aggregated"] == 1 and res["failed"] == 3
    assert {"code": "a", "reason": "duplicate code in request"} in res["errors"]
    assert {"code": "b", "reason": "already aggregated"} in res["errors"]
    assert {"code": "c", "reason": "not found"} in res["errors"]
    assert ok.is_aggregated and ok.aggregated_at is not None
    assert len(emit.calls) == 1
    assert emit.calls[0][0][2][0][0] == "a"


def test_empty_codes(patch_db, session, emit):
    patch_db("tasks.aggregation")
    session.get.return_value = SimpleNamespace(batch_number=1)
    session.scalars.return_value = []
    res = aggregate_products_batch.delay(1, []).get()
    assert res == {"success": True, "total": 0, "aggregated": 0, "failed": 0, "errors": []}
    assert emit.calls == []


def test_progress_reported(patch_db, session, emit):
    patch_db("tasks.aggregation")
    session.get.return_value = SimpleNamespace(batch_number=1)
    codes = [f"c{i}" for i in range(120)]
    session.scalars.return_value = [_p(c) for c in codes]
    with patch.object(aggregate_products_batch, "update_state") as us:
        aggregate_products_batch.delay(1, codes).get()
    assert us.call_count >= 2
    assert us.call_args_list[0].kwargs["state"] == "PROGRESS"
    assert us.call_args_list[0].kwargs["meta"]["current"] == 50


def test_db_error_retry_backoff(patch_db, session, emit):
    patch_db("tasks.aggregation")
    err = DBAPIError("s", {}, Exception("x"))
    session.get.side_effect = err
    with patch.object(aggregate_products_batch, "retry", side_effect=RuntimeError("r")) as r:
        with pytest.raises(RuntimeError):
            aggregate_products_batch.delay(1, ["a"]).get()
    assert r.call_args.kwargs["countdown"] == 1
