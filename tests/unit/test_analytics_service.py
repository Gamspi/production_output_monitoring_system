from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from domen.exceptions.batch_exceptions import (
    BatchesNotFoundException,
    BatchNotFoundException,
)
from domen.services.analytics_service import (
    TOP_WORK_CENTERS_LIMIT,
    AnalyticsService,
)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def svc():
    br, pr = MagicMock(), MagicMock()
    br.count = AsyncMock(return_value=0)
    br.get_shift_statistics = AsyncMock(return_value=[])
    br.get_top_work_centers = AsyncMock(return_value=[])
    br.get_by_id = AsyncMock()
    br.get_comparison_stats = AsyncMock(return_value=[])
    pr.count_stats = AsyncMock(return_value=(0, 0))
    return AnalyticsService(br, pr)


async def test_dashboard_empty_db(svc, cache):
    r = await svc.get_dashboard_statistics()
    assert r.summary.total_batches == 0
    assert r.summary.aggregation_rate == 0.0
    assert r.by_shift == {} and r.top_work_centers == []
    cache.set.assert_awaited_once()
    svc.batch_repository.get_top_work_centers.assert_awaited_once_with(
        limit=TOP_WORK_CENTERS_LIMIT)


async def test_dashboard_cache_hit_skips_repos(svc, cache):
    cache.get.return_value = {"cached": True}
    r = await svc.get_dashboard_statistics()
    assert r == {"cached": True}
    svc.batch_repository.count.assert_not_awaited()


async def test_dashboard_counts_routed(svc):
    async def count(**kw):
        return {(): 10, (("status", "active"),): 6, (("status", "closed"),): 4,
                (("is_today", True),): 3,
                (("is_today", True), ("status", "closed")): 1}[
            tuple(sorted(kw.items()))]
    svc.batch_repository.count.side_effect = count
    svc.product_repository.count_stats.side_effect = (
        lambda **kw: (2, 1) if kw else (20, 10))
    r = await svc.get_dashboard_statistics()
    assert (r.summary.total_batches, r.summary.active_batches,
            r.summary.closed_batches) == (10, 6, 4)
    assert r.summary.aggregation_rate == 50.0
    assert r.today.batches_created == 3 and r.today.batches_closed == 1
    assert r.today.products_added == 2 and r.today.products_aggregated == 1


async def test_batch_statistics_not_found(svc):
    svc.batch_repository.get_by_id.return_value = None
    with pytest.raises(BatchNotFoundException):
        await svc.get_batch_statistics(42)
    svc.product_repository.count_stats.assert_not_awaited()


async def test_batch_statistics_ok_no_products(svc):
    svc.batch_repository.get_by_id.return_value = SimpleNamespace(
        id=1, is_closed=False, batch_number=1, batch_date=START.date(), team="A",
        shift_start=START, shift_end=START + timedelta(hours=8))
    r = await svc.get_batch_statistics(1)
    assert r.production_stats.total_products == 0
    assert r.production_stats.aggregation_rate == 0.0
    svc.product_repository.count_stats.assert_awaited_once_with(batch_id=1)


def cmp_row(id):
    return SimpleNamespace(id=id, batch_number=id, total_products=10, aggregated=5,
                           shift_start=START, shift_end=START + timedelta(hours=5))


async def test_compare_missing_ids(svc):
    svc.batch_repository.get_comparison_stats.return_value = [cmp_row(1)]
    with pytest.raises(BatchesNotFoundException) as e:
        await svc.compare_batches([1, 2, 3])
    assert e.value.status_code == 404
    assert "[2, 3]" in e.value.message


async def test_compare_dedups_and_keeps_order(svc):
    svc.batch_repository.get_comparison_stats.return_value = [cmp_row(1), cmp_row(2)]
    r = await svc.compare_batches([2, 1, 2])
    assert [c.batch_id for c in r.comparison] == [2, 1]
    svc.batch_repository.get_comparison_stats.assert_awaited_once_with([2, 1])
