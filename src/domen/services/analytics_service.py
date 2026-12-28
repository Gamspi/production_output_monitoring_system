from datetime import datetime, timezone

from api.v1.schemas.analytics import (
    BatchStatisticsResponse,
    CompareBatchesResponse,
    DashboardStatsResponse,
)
from core.cache.cache import cached
from core.cache.cache_keys import CachePrefix
from data.repositories.batch_repository import BatchRepository
from data.repositories.product_repository import ProductRepository
from domen.exceptions.batch_exceptions import (
    BatchesNotFoundException,
    BatchNotFoundException,
)
from domen.mappers.analitics_mapper import AnalyticMapper

TOP_WORK_CENTERS_LIMIT = 10
DASHBOARD_STATS_TTL = 300


class AnalyticsService:
    def __init__(
        self,
        batch_repository: BatchRepository,
        product_repository: ProductRepository,
    ):
        self.batch_repository = batch_repository
        self.product_repository = product_repository

    @cached(ttl=DASHBOARD_STATS_TTL, key_prefix=CachePrefix.DASHBOARD_STATS)
    async def get_dashboard_statistics(self) -> DashboardStatsResponse:
        # Последовательные await: одна AsyncSession не поддерживает параллельные запросы
        total_batches = await self.batch_repository.count()
        active_batches = await self.batch_repository.count(status="active")
        closed_batches = await self.batch_repository.count(status="closed")
        total_products, aggregated_products = (
            await self.product_repository.count_stats()
        )

        batches_created_today = await self.batch_repository.count(is_today=True)
        batches_closed_today = await self.batch_repository.count(
            is_today=True, status="closed"
        )
        products_added_today, aggregated_products_today = (
            await self.product_repository.count_stats(is_today=True)
        )

        shift_rows = await self.batch_repository.get_shift_statistics()
        top_work_center_rows = await self.batch_repository.get_top_work_centers(
            limit=TOP_WORK_CENTERS_LIMIT
        )

        return AnalyticMapper.to_dashboard_statistics(
            total_batches=total_batches,
            active_batches=active_batches,
            closed_batches=closed_batches,
            total_products=total_products,
            aggregated_products=aggregated_products,
            batches_created_today=batches_created_today,
            batches_closed_today=batches_closed_today,
            products_added_today=products_added_today,
            aggregated_products_today=aggregated_products_today,
            shift_rows=shift_rows,
            top_work_center_rows=top_work_center_rows,
            cached_at=datetime.now(timezone.utc),
        )

    @cached(ttl=300, key_prefix=CachePrefix.BATCH_STATISTICS)
    async def get_batch_statistics(self, batch_id: int) -> BatchStatisticsResponse:
        batch = await self.batch_repository.get_by_id(batch_id)
        if batch is None:
            raise BatchNotFoundException(batch_id=batch_id)

        total_products, aggregated = await self.product_repository.count_stats(
            batch_id=batch_id
        )

        return AnalyticMapper.to_batch_statistics(
            batch=batch,
            total_products=total_products,
            aggregated=aggregated,
            now=datetime.now(timezone.utc),
        )

    async def compare_batches(self, batch_ids: list[int]) -> CompareBatchesResponse:
        unique_ids = list(dict.fromkeys(batch_ids))
        rows_by_id = {
            row.id: row
            for row in await self.batch_repository.get_comparison_stats(unique_ids)
        }

        missing_ids = [i for i in unique_ids if i not in rows_by_id]
        if missing_ids:
            raise BatchesNotFoundException(batch_ids=missing_ids)

        return AnalyticMapper.to_compare_batches([rows_by_id[i] for i in unique_ids])
