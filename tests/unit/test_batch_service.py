from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.v1.schemas.batches import BatchAggregate, BatchCreate, BatchFilterParams, BatchUpdate
from domen.exceptions.batch_exceptions import BatchNotFoundException, BatchNotUniqueException
from domen.services.batch_service import BatchService

D = date(2026, 1, 1)
T = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)


def bc(number=1, wc="wc1", d=D, **kw):
    data = {
        "СтатусЗакрытия": False, "ПредставлениеЗаданияНаСмену": "t",
        "РабочийЦентр": "WC", "Смена": "day", "Бригада": "A",
        "НомерПартии": number, "ДатаПартии": d, "Номенклатура": "n",
        "КодЕКН": "e", "ИдентификаторРЦ": wc, "ДатаВремяНачалаСмены": T,
        "ДатаВремяОкончанияСмены": T,
    }
    data.update(kw)
    return BatchCreate(**data)


def db_batch(id=1, number=1, closed=False, closed_at=None):
    return SimpleNamespace(id=id, batch_number=number, batch_date=D,
                           nomenclature="n", is_closed=closed, closed_at=closed_at)


@pytest.fixture
def svc(cache):
    br, wr, pr, ws = MagicMock(), MagicMock(), MagicMock(), MagicMock()
    for n in ("get_by_id", "get_existing_number_date_pairs", "create_list", "commit",
              "get_batch_by_id_with_products", "update_is_closed", "get_all_by_filter"):
        setattr(br, n, AsyncMock())
    br.get_existing_number_date_pairs.return_value = set()
    wr.get_by_identifier = AsyncMock()
    wr.create = AsyncMock()
    for n in ("count_stats", "commit", "get_products_by_batch_and_codes"):
        setattr(pr, n, AsyncMock())
    ws.emit_event = AsyncMock()
    return BatchService(br, wr, pr, cache, ws)


# ---------- ensure_batch_exists ----------
async def test_ensure_exists(svc):
    svc.batch_repository.get_by_id.return_value = db_batch()
    assert await svc.ensure_batch_exists(1) is None


async def test_ensure_not_found(svc):
    svc.batch_repository.get_by_id.return_value = None
    with pytest.raises(BatchNotFoundException):
        await svc.ensure_batch_exists(1)


# ---------- create_batches ----------
async def test_create_existing_pair_conflict(svc):
    svc.batch_repository.get_existing_number_date_pairs.return_value = {(1, D)}
    with pytest.raises(BatchNotUniqueException) as e:
        await svc.create_batches([bc()])
    assert e.value.status_code == 409
    svc.batch_repository.create_list.assert_not_awaited()


async def test_create_duplicate_within_request(svc):
    svc.work_center_repository.get_by_identifier.return_value = SimpleNamespace(id=1)
    with pytest.raises(BatchNotUniqueException):
        await svc.create_batches([bc(1), bc(1)])
    svc.batch_repository.create_list.assert_not_awaited()
    svc.batch_repository.commit.assert_not_awaited()


async def test_create_same_number_different_date_ok(svc):
    svc.work_center_repository.get_by_identifier.return_value = SimpleNamespace(id=1)
    svc.batch_repository.create_list.return_value = [db_batch(1), db_batch(2)]
    r = await svc.create_batches([bc(1), bc(1, d=date(2026, 1, 2))])
    assert len(r) == 2


async def test_workcenter_get_existing_not_created(svc, cache):
    svc.work_center_repository.get_by_identifier.return_value = SimpleNamespace(id=7)
    svc.batch_repository.create_list.return_value = [db_batch()]
    await svc.create_batches([bc()])
    svc.work_center_repository.create.assert_not_awaited()
    rows = svc.batch_repository.create_list.await_args.args[0]
    assert rows[0]["work_center_id"] == 7


async def test_workcenter_created_when_missing(svc):
    svc.work_center_repository.get_by_identifier.return_value = None
    svc.work_center_repository.create.return_value = SimpleNamespace(id=9)
    svc.batch_repository.create_list.return_value = [db_batch()]
    await svc.create_batches([bc(wc="NEW")])
    svc.work_center_repository.create.assert_awaited_once_with(
        identifier="NEW", name="WC")
    assert svc.batch_repository.create_list.await_args.args[0][0]["work_center_id"] == 9


async def test_workcenter_created_once_per_identifier_in_request(svc):
    """Два батча с одним новым РЦ: get_or_create должен создать РЦ один раз."""
    created = SimpleNamespace(id=9)
    state = {"made": False}

    async def get(identifier):
        return created if state["made"] else None

    async def create(identifier, name):
        state["made"] = True
        return created

    svc.work_center_repository.get_by_identifier.side_effect = get
    svc.work_center_repository.create.side_effect = create
    svc.batch_repository.create_list.return_value = [db_batch(1), db_batch(2)]
    await svc.create_batches([bc(1, wc="NEW"), bc(2, wc="NEW")])
    assert svc.work_center_repository.create.await_count == 1


async def test_create_emits_events_and_invalidates_cache(svc, cache):
    svc.work_center_repository.get_by_identifier.return_value = SimpleNamespace(id=1)
    svc.batch_repository.create_list.return_value = [db_batch(1), db_batch(2, 2)]
    r = await svc.create_batches([bc(1), bc(2)])
    assert [b.id for b in r] == [1, 2]
    assert svc.webhook_service.emit_event.await_count == 2
    ev = svc.webhook_service.emit_event.await_args_list[0].kwargs
    assert ev["event_type"] == "batch_created"
    assert ev["data"]["batch_date"] == D.isoformat()
    assert ev["data"]["work_center"] == "WC"
    cache.delete.assert_awaited_once()
    cache.delete_pattern.assert_awaited_once()


async def test_create_empty_list(svc):
    svc.batch_repository.create_list.return_value = []
    assert await svc.create_batches([]) == []
    svc.webhook_service.emit_event.assert_not_awaited()


# ---------- get_batch_with_products / list ----------
async def test_get_with_products_not_found(svc):
    svc.batch_repository.get_batch_by_id_with_products.return_value = None
    with pytest.raises(BatchNotFoundException):
        await svc.get_batch_with_products(1)


async def test_get_with_products_ok(svc, cache):
    b = db_batch()
    b.products = []
    svc.batch_repository.get_batch_by_id_with_products.return_value = b
    r = await svc.get_batch_with_products(1)
    assert r.products == []
    cache.set.assert_awaited_once()


async def test_list_empty(svc):
    svc.batch_repository.get_all_by_filter.return_value = []
    assert await svc.get_batches_list(BatchFilterParams()) == []
    kw = svc.batch_repository.get_all_by_filter.await_args.kwargs
    assert kw["limit"] == 20 and kw["offset"] == 0


def test_filter_limit_bounds():
    BatchFilterParams(limit=100)
    with pytest.raises(ValueError):
        BatchFilterParams(limit=101)


# ---------- update_batch ----------
async def test_update_not_found_on_get(svc):
    svc.batch_repository.get_by_id.return_value = None
    with pytest.raises(BatchNotFoundException):
        await svc.update_batch(1, BatchUpdate(is_closed=True))
    svc.batch_repository.update_is_closed.assert_not_awaited()


async def test_update_not_found_on_update(svc):
    svc.batch_repository.get_by_id.return_value = db_batch()
    svc.batch_repository.update_is_closed.return_value = None
    with pytest.raises(BatchNotFoundException):
        await svc.update_batch(1, BatchUpdate(is_closed=True))
    svc.batch_repository.commit.assert_not_awaited()


async def test_close_emits_batch_closed_with_stats(svc, cache):
    svc.batch_repository.get_by_id.return_value = db_batch(closed=False)
    svc.batch_repository.update_is_closed.return_value = db_batch(closed=True, closed_at=T)
    svc.product_repository.count_stats.return_value = (3, 1)
    r = await svc.update_batch(1, BatchUpdate(is_closed=True))
    assert r.is_closed
    svc.batch_repository.update_is_closed.assert_awaited_once_with(1, is_closed=True)
    data = svc.webhook_service.emit_event.await_args.kwargs["data"]
    assert svc.webhook_service.emit_event.await_args.kwargs["event_type"] == "batch_closed"
    assert data["statistics"] == {"total_products": 3, "aggregated": 1,
                                  "aggregation_rate": 33.33}
    assert data["closed_at"] == T.isoformat()
    cache.delete_many.assert_awaited_once()
    cache.delete_pattern.assert_awaited_once()


async def test_close_with_zero_products_no_division_error(svc):
    svc.batch_repository.get_by_id.return_value = db_batch(closed=False)
    svc.batch_repository.update_is_closed.return_value = db_batch(closed=True)
    svc.product_repository.count_stats.return_value = (0, 0)
    await svc.update_batch(1, BatchUpdate(is_closed=True))
    data = svc.webhook_service.emit_event.await_args.kwargs["data"]
    assert data["statistics"]["aggregation_rate"] == 0
    assert data["closed_at"] is None


async def test_reopen_no_event(svc):
    svc.batch_repository.get_by_id.return_value = db_batch(closed=True)
    svc.batch_repository.update_is_closed.return_value = db_batch(closed=False)
    await svc.update_batch(1, BatchUpdate(is_closed=False))
    svc.webhook_service.emit_event.assert_not_awaited()


async def test_close_already_closed_no_event(svc):
    svc.batch_repository.get_by_id.return_value = db_batch(closed=True)
    svc.batch_repository.update_is_closed.return_value = db_batch(closed=True)
    await svc.update_batch(1, BatchUpdate(is_closed=True))
    svc.webhook_service.emit_event.assert_not_awaited()


async def test_open_already_open_no_event(svc):
    svc.batch_repository.get_by_id.return_value = db_batch(closed=False)
    svc.batch_repository.update_is_closed.return_value = db_batch(closed=False)
    await svc.update_batch(1, BatchUpdate(is_closed=False))
    svc.webhook_service.emit_event.assert_not_awaited()


async def test_team_change_emits_batch_updated(svc):
    previous = db_batch(closed=False)
    previous.team = "A"
    updated = db_batch(closed=False)
    updated.team = "Бригада Петрова"
    svc.batch_repository.get_by_id.return_value = previous
    svc.batch_repository.update_is_closed.return_value = updated
    await svc.update_batch(1, BatchUpdate(is_closed=False, team="Бригада Петрова"))
    svc.batch_repository.update_is_closed.assert_awaited_once_with(
        1, is_closed=False, team="Бригада Петрова"
    )
    svc.webhook_service.emit_event.assert_awaited_once_with(
        event_type="batch_updated",
        data={"id": 1, "batch_number": 1, "changes": {"team": "Бригада Петрова"}},
    )


async def test_same_team_does_not_emit_batch_updated(svc):
    previous = db_batch(closed=False)
    previous.team = "A"
    svc.batch_repository.get_by_id.return_value = previous
    svc.batch_repository.update_is_closed.return_value = previous
    await svc.update_batch(1, BatchUpdate(is_closed=False, team="A"))
    svc.webhook_service.emit_event.assert_not_awaited()


async def test_close_with_team_change_emits_both_events(svc):
    previous = db_batch(closed=False)
    previous.team = "A"
    updated = db_batch(closed=True, closed_at=T)
    updated.team = "Бригада Петрова"
    svc.batch_repository.get_by_id.return_value = previous
    svc.batch_repository.update_is_closed.return_value = updated
    svc.product_repository.count_stats.return_value = (0, 0)
    await svc.update_batch(1, BatchUpdate(is_closed=True, team="Бригада Петрова"))
    events = [
        call.kwargs["event_type"]
        for call in svc.webhook_service.emit_event.await_args_list
    ]
    assert events == ["batch_updated", "batch_closed"]
    assert svc.webhook_service.emit_event.await_args_list[0].kwargs["data"]["changes"] == {
        "team": "Бригада Петрова"
    }


# ---------- batch_aggregate ----------
def prod(code, agg=False):
    return SimpleNamespace(unique_code=code, is_aggregated=agg, aggregated_at=None)


async def test_aggregate_batch_not_found(svc):
    svc.batch_repository.get_by_id.return_value = None
    with pytest.raises(BatchNotFoundException):
        await svc.batch_aggregate(1, BatchAggregate(unique_codes=["a"]))
    svc.product_repository.commit.assert_not_awaited()


async def test_aggregate_empty_codes(svc):
    svc.batch_repository.get_by_id.return_value = db_batch()
    svc.product_repository.get_products_by_batch_and_codes.return_value = []
    r = await svc.batch_aggregate(1, BatchAggregate(unique_codes=[]))
    assert (r.total, r.aggregated, r.failed, r.errors) == (0, 0, 0, [])
    svc.webhook_service.emit_event.assert_not_awaited()


async def test_aggregate_mixed(svc, cache):
    svc.batch_repository.get_by_id.return_value = db_batch()
    ok, already = prod("ok"), prod("done", agg=True)
    svc.product_repository.get_products_by_batch_and_codes.return_value = [ok, already]
    r = await svc.batch_aggregate(
        1, BatchAggregate(unique_codes=["ok", "missing", "done", "ok"]))
    assert r.total == 4 and r.aggregated == 1 and r.failed == 3
    reasons = {(e.code, e.reason) for e in r.errors}
    assert reasons == {("missing", "Product not found"),
                       ("done", "Product is already aggregated"),
                       ("ok", "Duplicate code in request")}
    assert ok.is_aggregated and ok.aggregated_at is not None
    svc.product_repository.commit.assert_awaited_once()
    assert svc.webhook_service.emit_event.await_count == 1
    ev = svc.webhook_service.emit_event.await_args.kwargs
    assert ev["event_type"] == "product_aggregated"
    assert ev["data"]["unique_code"] == "ok"
    cache.delete_many.assert_awaited_once()


async def test_aggregate_all_missing(svc):
    svc.batch_repository.get_by_id.return_value = db_batch()
    svc.product_repository.get_products_by_batch_and_codes.return_value = []
    r = await svc.batch_aggregate(1, BatchAggregate(unique_codes=["a", "b"]))
    assert r.aggregated == 0 and r.failed == 2 and len(r.errors) == 2


def test_aggregate_codes_limit():
    BatchAggregate(unique_codes=["x"] * 100)
    with pytest.raises(ValueError):
        BatchAggregate(unique_codes=["x"] * 101)
