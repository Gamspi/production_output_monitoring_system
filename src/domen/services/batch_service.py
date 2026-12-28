from datetime import datetime, timezone
import logging
from api.v1.schemas.batches import (
    BatchCreate,
    BatchUpdate,
    BatchFilterParams,
    ShowBatchWithProducts,
    BatchAggregate,
    AggregateError,
    ShowBatch,
    ShowBatchAggregate,
)
from core.cache.cache import RedisCache, cached
from core.cache.cache_keys import CachePrefix
from data.repositories.batch_repository import BatchRepository
from data.repositories.product_repository import ProductRepository
from data.repositories.work_center_repository import WorkCenterRepository
from domen.exceptions.batch_exceptions import (
    BatchNotFoundException,
    BatchNotUniqueException,
)
from domen.mappers.batch_mapper import BatchMapper
from domen.services.webhook_service import WebhookService

logger = logging.getLogger(__name__)


class BatchService:

    def __init__(
        self,
        batch_repository: BatchRepository,
        work_center_repository: WorkCenterRepository,
        product_repository: ProductRepository,
        cache: RedisCache,
        webhook_service: WebhookService
    ):
        self.batch_repository = batch_repository
        self.work_center_repository = work_center_repository
        self.product_repository = product_repository
        self.cache = cache
        self.webhook_service = webhook_service

    async def ensure_batch_exists(self, batch_id: int) -> None:
        batch = await self.batch_repository.get_by_id(batch_id)
        if not batch:
            logger.warning("Batch %s not found", batch_id)
            raise BatchNotFoundException(batch_id=batch_id)

    async def create_batches(self, batches: list[BatchCreate]) -> list[ShowBatch]:
        requested_pairs = [(b.batch_number, b.batch_date) for b in batches]
        existing_pairs = await self.batch_repository.get_existing_number_date_pairs(
            requested_pairs
        )
        if existing_pairs:
            batch_number, batch_date = next(iter(existing_pairs))

            logger.warning(
                "Batch (batch_number=%s, batch_date=%s) already exists in DB",
                batch_number,
                batch_date,
            )
            raise BatchNotUniqueException(
                batch_number=batch_number, batch_data=batch_date
            )

        batches_for_creating = []
        seen_batch_keys = set()

        for batch in batches:
            batch_key = (batch.batch_number, batch.batch_date)
            if batch_key in seen_batch_keys:
                logger.warning(
                    "Batch (batch_number=%s, batch_date=%s) duplicated within request",
                    batch.batch_number,
                    batch.batch_date,
                )
                raise BatchNotUniqueException(
                    batch_number=batch.batch_number, batch_data=batch.batch_date
                )
            seen_batch_keys.add(batch_key)
            work_center = await self.work_center_repository.get_by_identifier(
                identifier=batch.work_center_identifier
            )
            if not work_center:
                work_center = await self.work_center_repository.create(
                    identifier=batch.work_center_identifier,
                    name=batch.work_center_name,
                )

            batches_for_creating.append(
                {
                    "is_closed": batch.is_closed,
                    "task_description": batch.task_description,
                    "work_center_id": work_center.id,
                    "shift": batch.shift,
                    "team": batch.team,
                    "batch_number": batch.batch_number,
                    "batch_date": batch.batch_date,
                    "nomenclature": batch.nomenclature,
                    "ekn_code": batch.ekn_code,
                    "shift_start": batch.shift_start,
                    "shift_end": batch.shift_end,
                }
            )

        result = await self.batch_repository.create_list(batches_for_creating)

        await self.batch_repository.commit()

        for batch_input, batch in zip(batches, result):
            await self.webhook_service.emit_event(
                event_type="batch_created",
                data={
                    "id": batch.id,
                    "batch_number": batch.batch_number,
                    "batch_date": batch.batch_date.isoformat(),
                    "nomenclature": batch.nomenclature,
                    "work_center": batch_input.work_center_name,
                },
            )

        await self.cache.delete(self.cache.cache_key(CachePrefix.DASHBOARD_STATS))
        await self.cache.delete_pattern(f"{CachePrefix.BATCH_LIST}:*")
        logger.info("Created %d batches", len(result))
        return [BatchMapper.to_show_batch(batch) for batch in result]

    @cached(ttl=600, key_prefix=CachePrefix.BATCH_DETAIL)
    async def get_batch_with_products(self, batch_id: int) -> ShowBatchWithProducts:
        result = await self.batch_repository.get_batch_by_id_with_products(batch_id)
        if not result:
            logger.warning("Batch %s not found", batch_id)
            raise BatchNotFoundException(batch_id=batch_id)

        return BatchMapper.to_show_batch_with_products(result)

    async def update_batch(
        self,
        batch_id: int,
        batch_update_data: BatchUpdate,
    ) -> ShowBatch:
        previous = await self.batch_repository.get_by_id(batch_id)
        if not previous:
            logger.warning("Batch %s not found for update", batch_id)
            raise BatchNotFoundException(batch_id=batch_id)
        was_closed = previous.is_closed
        sent = batch_update_data.model_dump(exclude_unset=True)
        changes = {}
        update_kwargs = {"is_closed": batch_update_data.is_closed}
        if "team" in sent and sent["team"] is not None:
            update_kwargs["team"] = sent["team"]
            if sent["team"] != previous.team:
                changes["team"] = sent["team"]

        result = await self.batch_repository.update_is_closed(batch_id, **update_kwargs)
        if not result:
            logger.warning("Batch %s not found for update", batch_id)
            raise BatchNotFoundException(batch_id=batch_id)

        await self.batch_repository.commit()

        if changes:
            await self.webhook_service.emit_event(
                event_type="batch_updated",
                data={
                    "id": result.id,
                    "batch_number": result.batch_number,
                    "changes": changes,
                },
            )

        if not was_closed and result.is_closed:
            total, aggregated = await self.product_repository.count_stats(batch_id=batch_id)
            aggregation_rate = round(aggregated / total * 100, 2) if total else 0
            await self.webhook_service.emit_event(
                event_type="batch_closed",
                data={
                    "id": result.id,
                    "batch_number": result.batch_number,
                    "closed_at": (
                        result.closed_at.isoformat() if result.closed_at else None
                    ),
                    "statistics": {
                        "total_products": total,
                        "aggregated": aggregated,
                        "aggregation_rate": aggregation_rate,
                    },
                },
            )

        await self.cache.delete_many(
            self.cache.cache_key(CachePrefix.BATCH_DETAIL, batch_id),
            self.cache.cache_key(CachePrefix.BATCH_STATISTICS, batch_id),
            self.cache.cache_key(CachePrefix.DASHBOARD_STATS),
        )
        await self.cache.delete_pattern(f"{CachePrefix.BATCH_LIST}:*")
        logger.info(
            "Batch %s updated: is_closed=%s", batch_id, batch_update_data.is_closed
        )
        return BatchMapper.to_show_batch(result)

    @cached(ttl=60, key_prefix=CachePrefix.BATCH_LIST)
    async def get_batches_list(self, params: BatchFilterParams) -> list[ShowBatch]:

        result = await self.batch_repository.get_all_by_filter(
            limit=params.limit,
            offset=params.offset,
            is_closed=params.is_closed,
            shift=params.shift,
            work_center_id=params.work_center_id,
            batch_date=params.batch_date,
            batch_number=params.batch_number,
        )

        return [BatchMapper.to_show_batch(batch) for batch in result]

    async def batch_aggregate(
        self, batch_id: int, aggregate_data: BatchAggregate
    ) -> ShowBatchAggregate:
        aggregated: set[str] = set()
        aggregated_at_by_code: dict[str, datetime] = {}
        total = len(aggregate_data.unique_codes)
        errors: list[AggregateError] = []

        current_batch = await self.batch_repository.get_by_id(batch_id)
        if not current_batch:
            logger.warning("Batch %s not found for aggregation", batch_id)
            raise BatchNotFoundException(batch_id=batch_id)
        products = await self.product_repository.get_products_by_batch_and_codes(
            batch_id=batch_id, codes=aggregate_data.unique_codes
        )
        products = {product.unique_code: product for product in products}
        for code in aggregate_data.unique_codes:
            product = products.get(code)
            if product is None:
                errors.append(
                    BatchMapper.to_show_aggregate_error(
                        code=code,
                        reason="Product not found",
                    )
                )
                continue

            if code in aggregated:
                errors.append(
                    BatchMapper.to_show_aggregate_error(
                        code=code,
                        reason="Duplicate code in request",
                    )
                )
                continue

            if product.is_aggregated:
                errors.append(
                    BatchMapper.to_show_aggregate_error(
                        code=code,
                        reason="Product is already aggregated",
                    )
                )
                continue

            aggregated_at = datetime.now(timezone.utc)
            product.is_aggregated = True
            product.aggregated_at = aggregated_at
            aggregated.add(code)
            aggregated_at_by_code[code] = aggregated_at
        await self.product_repository.commit()

        for code in aggregated:
            await self.webhook_service.emit_event(
                event_type="product_aggregated",
                data={
                    "unique_code": code,
                    "batch_id": batch_id,
                    "batch_number": current_batch.batch_number,
                    "aggregated_at": aggregated_at_by_code[code].isoformat(),
                },
            )

        await self.cache.delete_many(
            self.cache.cache_key(CachePrefix.BATCH_DETAIL, batch_id),
            self.cache.cache_key(CachePrefix.BATCH_STATISTICS, batch_id),
            self.cache.cache_key(CachePrefix.DASHBOARD_STATS),
        )

        logger.info(
            "Batch %s aggregation: total=%d aggregated=%d failed=%d",
            batch_id,
            total,
            len(aggregated),
            total - len(aggregated),
        )

        return BatchMapper.to_show_aggregate(
            total=total,
            errors=errors,
            aggregated=len(aggregated),
        )
