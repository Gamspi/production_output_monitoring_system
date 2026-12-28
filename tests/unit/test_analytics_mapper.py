from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from domen.mappers.analitics_mapper import MIN_ELAPSED_HOURS, AnalyticMapper

START = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
END = START + timedelta(hours=8)


def make_batch(is_closed=False, start=START, end=END):
    return SimpleNamespace(
        id=1, is_closed=is_closed, batch_number=7, batch_date=start.date(),
        team="A", shift_start=start, shift_end=end,
    )


def stats(batch, total, agg, now):
    return AnalyticMapper.to_batch_statistics(batch, total, agg, now)


def test_rate_zero_total():
    assert AnalyticMapper._rate(0, 0) == 0.0
    assert AnalyticMapper._rate(5, 0) == 0.0


def test_rate_rounding():
    assert AnalyticMapper._rate(1, 3) == 33.33
    assert AnalyticMapper._rate(3, 3) == 100.0


def test_batch_stats_elapsed_zero():
    r = stats(make_batch(), 10, 5, START)
    assert r.timeline.elapsed_hours == 0
    assert r.timeline.products_per_hour == 0.0
    assert r.team_performance.efficiency_score == 0.0
    assert r.timeline.estimated_completion is None


def test_batch_stats_now_before_shift_start():
    r = stats(make_batch(), 10, 5, START - timedelta(hours=3))
    assert r.timeline.elapsed_hours == 0
    assert r.timeline.products_per_hour == 0.0


def test_batch_stats_below_min_elapsed():
    now = START + timedelta(hours=MIN_ELAPSED_HOURS) - timedelta(seconds=1)
    r = stats(make_batch(), 10, 5, now)
    assert r.timeline.products_per_hour == 0.0
    assert r.team_performance.efficiency_score == 0.0


def test_batch_stats_total_zero():
    r = stats(make_batch(), 0, 0, START + timedelta(hours=2))
    assert r.production_stats.aggregation_rate == 0.0
    assert r.production_stats.remaining == 0
    assert r.timeline.products_per_hour == 0.0
    assert r.timeline.estimated_completion is None
    assert r.team_performance.efficiency_score == 0.0


def test_batch_stats_midshift_values():
    now = START + timedelta(hours=4)
    r = stats(make_batch(), 100, 40, now)
    assert r.timeline.shift_duration_hours == 8
    assert r.timeline.elapsed_hours == 4
    assert r.timeline.products_per_hour == 10.0
    assert r.production_stats.remaining == 60
    # ожидаем 50%, факт 40% -> 80
    assert r.team_performance.efficiency_score == 80.0
    assert r.timeline.estimated_completion == now + timedelta(hours=6)


def test_batch_stats_efficiency_capped_at_100():
    r = stats(make_batch(), 100, 90, START + timedelta(hours=1))
    assert r.team_performance.efficiency_score == 100.0


def test_batch_stats_elapsed_capped_by_shift_end():
    r = stats(make_batch(), 10, 5, END + timedelta(hours=5))
    assert r.timeline.elapsed_hours == 8


def test_batch_stats_zero_duration_shift():
    b = make_batch(end=START)
    r = stats(b, 10, 5, START + timedelta(hours=1))
    assert r.timeline.shift_duration_hours == 0
    assert r.team_performance.efficiency_score == 0.0


def test_batch_stats_negative_duration_clamped():
    b = make_batch(end=START - timedelta(hours=1))
    r = stats(b, 10, 5, START + timedelta(hours=1))
    assert r.timeline.shift_duration_hours == 0
    assert r.timeline.elapsed_hours == 0


def test_batch_stats_closed_has_no_estimate():
    r = stats(make_batch(is_closed=True), 100, 10, START + timedelta(hours=4))
    assert r.timeline.estimated_completion is None


def test_batch_stats_all_aggregated_no_estimate():
    r = stats(make_batch(), 10, 10, START + timedelta(hours=4))
    assert r.production_stats.remaining == 0
    assert r.timeline.estimated_completion is None


def test_batch_stats_nothing_aggregated_no_estimate():
    r = stats(make_batch(), 10, 0, START + timedelta(hours=4))
    assert r.timeline.products_per_hour == 0.0
    assert r.timeline.estimated_completion is None


def row(**kw):
    return SimpleNamespace(**kw)


def cmp_row(id, total, agg, hours=8):
    return row(id=id, batch_number=id, total_products=total, aggregated=agg,
               shift_start=START, shift_end=START + timedelta(hours=hours))


def test_compare_empty():
    r = AnalyticMapper.to_compare_batches([])
    assert r.comparison == []
    assert r.average.aggregation_rate == 0.0
    assert r.average.products_per_hour == 0.0


def test_compare_values_and_average():
    r = AnalyticMapper.to_compare_batches([cmp_row(1, 100, 80), cmp_row(2, 50, 10)])
    assert [c.rate for c in r.comparison] == [80.0, 20.0]
    assert [c.products_per_hour for c in r.comparison] == [10.0, 1.25]
    assert r.average.aggregation_rate == 50.0
    assert r.average.products_per_hour == 5.62 or r.average.products_per_hour == 5.63


def test_compare_zero_total_and_zero_duration():
    r = AnalyticMapper.to_compare_batches([cmp_row(1, 0, 0, hours=0)])
    c = r.comparison[0]
    assert c.rate == 0.0
    assert c.products_per_hour == 0.0
    assert c.duration_hours == 0.0


def test_compare_negative_duration():
    r = AnalyticMapper.to_compare_batches([cmp_row(1, 10, 5, hours=-2)])
    c = r.comparison[0]
    assert c.duration_hours == 0.0
    assert c.products_per_hour == 0.0


def dash(**over):
    args = dict(
        total_batches=0, active_batches=0, closed_batches=0, total_products=0,
        aggregated_products=0, batches_created_today=0, batches_closed_today=0,
        products_added_today=0, aggregated_products_today=0, shift_rows=[],
        top_work_center_rows=[], cached_at=START,
    )
    args.update(over)
    return AnalyticMapper.to_dashboard_statistics(**args)


def test_dashboard_empty():
    r = dash()
    assert r.summary.aggregation_rate == 0.0
    assert r.by_shift == {}
    assert r.top_work_centers == []


def test_dashboard_rows_mapped():
    r = dash(
        total_products=4, aggregated_products=1,
        shift_rows=[row(shift="day", batches=2, products=4, aggregated=1)],
        top_work_center_rows=[
            row(identifier="wc1", name="WC", batches_count=2, products_count=0,
                aggregated_count=0),
            row(identifier="wc2", name="WC2", batches_count=1, products_count=3,
                aggregated_count=1),
        ],
    )
    assert r.summary.aggregation_rate == 25.0
    assert r.by_shift["day"].products == 4
    assert r.top_work_centers[0].aggregation_rate == 0.0
    assert r.top_work_centers[1].aggregation_rate == 33.33
    assert r.top_work_centers[1].id == "wc2"
