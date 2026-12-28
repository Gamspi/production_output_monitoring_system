from api.v1.schemas.batches import (
    ShowBatchWithProducts,
    ShowBatchAggregate,
    AggregateError,
    ShowBatch,
)
from data.models import Batch, Product
from domen.mappers.product_mapper import ProductMapper


class BatchMapper:
    @staticmethod
    def to_show_batch_with_products(batch: Batch) -> ShowBatchWithProducts:
        return ShowBatchWithProducts(
            id=batch.id,
            is_closed=batch.is_closed,
            batch_number=batch.batch_number,
            batch_date=batch.batch_date,
            products=[
                ProductMapper.to_show_product(product) for product in batch.products
            ],
        )

    @staticmethod
    def to_show_batch(batch: Batch) -> ShowBatch:
        return ShowBatch(
            id=batch.id,
            is_closed=batch.is_closed,
            batch_number=batch.batch_number,
            batch_date=batch.batch_date,
        )

    @staticmethod
    def to_show_aggregate_error(code: str, reason: str) -> AggregateError:
        return AggregateError(
            code=code,
            reason=reason,
        )

    @staticmethod
    def to_show_aggregate(
        total: int,
        errors: list[AggregateError],
        aggregated: int,
    ) -> ShowBatchAggregate:
        return ShowBatchAggregate(
            success=True,
            failed=total - aggregated,
            total=total,
            errors=errors,
            aggregated=aggregated,
        )
