from datetime import datetime, timedelta
from typing import Sequence

from sqlalchemy import Row

from api.v1.schemas.analytics import (
    BatchComparison,
    BatchProductionStats,
    BatchStatisticsResponse,
    BatchTimeline,
    CompareBatchesResponse,
    ComparisonAverage,
    DashboardStatsResponse,
    DashboardSummary,
    DashboardToday,
    ShiftStatistics,
    TeamPerformance,
    TopWorkCenter,
)
from data.models.batch import Batch
from domen.mappers.batch_mapper import BatchMapper

# Минимальное прошедшее время смены (1 минута), при меньшем темп не считаем
MIN_ELAPSED_HOURS = 1 / 60


class AnalyticMapper:
    @staticmethod
    def _rate(part: int, total: int) -> float:
        return round(part / total * 100, 2) if total else 0.0

    @staticmethod
    def to_dashboard_statistics(
        total_batches: int,
        active_batches: int,
        closed_batches: int,
        total_products: int,
        aggregated_products: int,
        batches_created_today: int,
        batches_closed_today: int,
        products_added_today: int,
        aggregated_products_today: int,
        shift_rows: Sequence[Row],
        top_work_center_rows: Sequence[Row],
        cached_at: datetime,
    ) -> DashboardStatsResponse:
        return DashboardStatsResponse(
            summary=DashboardSummary(
                total_batches=total_batches,
                active_batches=active_batches,
                closed_batches=closed_batches,
                total_products=total_products,
                aggregated_products=aggregated_products,
                aggregation_rate=AnalyticMapper._rate(
                    aggregated_products, total_products
                ),
            ),
            today=DashboardToday(
                batches_created=batches_created_today,
                batches_closed=batches_closed_today,
                products_added=products_added_today,
                products_aggregated=aggregated_products_today,
            ),
            by_shift={
                row.shift: ShiftStatistics(
                    batches=row.batches,
                    products=row.products,
                    aggregated=row.aggregated,
                )
                for row in shift_rows
            },
            top_work_centers=[
                TopWorkCenter(
                    id=row.identifier,
                    name=row.name,
                    batches_count=row.batches_count,
                    products_count=row.products_count,
                    aggregation_rate=AnalyticMapper._rate(
                        row.aggregated_count, row.products_count
                    ),
                )
                for row in top_work_center_rows
            ],
            cached_at=cached_at,
        )

    @staticmethod
    def to_batch_statistics(
        batch: Batch,
        total_products: int,
        aggregated: int,
        now: datetime,
    ) -> BatchStatisticsResponse:
        remaining = total_products - aggregated
        aggregation_rate = AnalyticMapper._rate(aggregated, total_products)

        shift_duration = max(
            (batch.shift_end - batch.shift_start).total_seconds() / 3600, 0.0
        )
        elapsed = max(
            (min(now, batch.shift_end) - batch.shift_start).total_seconds() / 3600,
            0.0,
        )

        if elapsed < MIN_ELAPSED_HOURS:
            products_per_hour = 0.0
            efficiency_score = 0.0
        else:
            products_per_hour = round(aggregated / elapsed, 2)
            # Эффективность = факт против ожидания: ожидаемый % агрегации растёт
            # линейно со временем смены (elapsed / duration * 100); score = фактический
            # % агрегации / ожидаемый * 100, ограничено сверху 100.
            expected_rate = elapsed / shift_duration * 100 if shift_duration > 0 else 0.0
            efficiency_score = (
                round(min(aggregation_rate / expected_rate * 100, 100), 2)
                if expected_rate > 0
                else 0.0
            )

        if batch.is_closed or remaining <= 0 or products_per_hour == 0:
            estimated_completion = None
        else:
            estimated_completion = now + timedelta(hours=remaining / products_per_hour)

        return BatchStatisticsResponse(
            batch_info=BatchMapper.to_show_batch(batch),
            production_stats=BatchProductionStats(
                total_products=total_products,
                aggregated=aggregated,
                remaining=remaining,
                aggregation_rate=aggregation_rate,
            ),
            timeline=BatchTimeline(
                shift_duration_hours=round(shift_duration, 2),
                elapsed_hours=round(elapsed, 2),
                products_per_hour=products_per_hour,
                estimated_completion=estimated_completion,
            ),
            team_performance=TeamPerformance(
                team=batch.team,
                avg_products_per_hour=products_per_hour,
                efficiency_score=efficiency_score,
            ),
        )

    @staticmethod
    def to_compare_batches(rows: Sequence[Row]) -> CompareBatchesResponse:
        comparison = []
        for row in rows:
            duration_hours = (row.shift_end - row.shift_start).total_seconds() / 3600
            # В отличие от get_batch_statistics, темп считаем по ПОЛНОЙ длительности
            # смены (shift_end - shift_start), а не по прошедшему времени
            products_per_hour = (
                round(row.aggregated / duration_hours, 2) if duration_hours > 0 else 0.0
            )
            comparison.append(
                BatchComparison(
                    batch_id=row.id,
                    batch_number=row.batch_number,
                    total_products=row.total_products,
                    aggregated=row.aggregated,
                    rate=AnalyticMapper._rate(row.aggregated, row.total_products),
                    duration_hours=round(max(duration_hours, 0.0), 2),
                    products_per_hour=products_per_hour,
                )
            )

        count = len(comparison)
        return CompareBatchesResponse(
            comparison=comparison,
            average=ComparisonAverage(
                aggregation_rate=(
                    round(sum(c.rate for c in comparison) / count, 2) if count else 0.0
                ),
                products_per_hour=(
                    round(sum(c.products_per_hour for c in comparison) / count, 2)
                    if count
                    else 0.0
                ),
            ),
        )
