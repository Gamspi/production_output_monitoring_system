import asyncio
import logging
import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from celery_app import celery_app
from core.database import get_sync_db
from tasks.async_resources import task_resources
from data.models import Batch, Product
from data.repositories.webhook_delivery_repository import WebhookDeliveryRepository
from data.repositories.webhook_subscription_repository import (
    WebhookSubscriptionRepository,
)
from domen.services.webhook_service import WebhookService

logger = logging.getLogger(__name__)

PROGRESS_EVERY_N = 50
PROGRESS_EVERY_SECONDS = 1.0


async def _emit_product_aggregated(
    batch_id: int, batch_number: int, aggregated_items: list[tuple[str, datetime]]
) -> None:
    async with task_resources() as res:
        async with res.session_maker() as session:
            webhook_service = WebhookService(
                webhook_subscription_repository=WebhookSubscriptionRepository(session),
                webhook_delivery_repository=WebhookDeliveryRepository(session),
            )
            for code, aggregated_at in aggregated_items:
                await webhook_service.emit_event(
                    event_type="product_aggregated",
                    data={
                        "unique_code": code,
                        "batch_id": batch_id,
                        "batch_number": batch_number,
                        "aggregated_at": aggregated_at.isoformat(),
                    },
                )


@celery_app.task(bind=True, max_retries=3)
def aggregate_products_batch(
    self, batch_id: int, unique_codes: list[str], user_id: int | None = None
):
    """
    Асинхронная массовая аггрегация продукции.

    Используется когда нужно аггрегировать >100 единиц продукции.
    Возвращает результаты через task result backend.

    Args:
        batch_id: ID партии
        unique_codes: Список уникальных кодов для аггрегации
        user_id: ID пользователя (для уведомлений)

    Returns:
        {
            "success": True,
            "total": 1000,
            "aggregated": 950,
            "failed": 50,
            "errors": [
                {"code": "ABC123", "reason": "already aggregated"},
                ...
            ]
        }
    """
    total = len(unique_codes)

    try:
        with get_sync_db() as session:
            batch = session.get(Batch, batch_id)
            if batch is None:
                logger.warning("aggregate_products_batch: batch %s not found", batch_id)
                return {
                    "success": False,
                    "reason": f"batch {batch_id} not found",
                }

            stmt = select(Product).where(
                Product.batch_id == batch_id,
                Product.unique_code.in_(unique_codes),
            )
            products_by_code = {
                product.unique_code: product for product in session.scalars(stmt)
            }

            errors: list[dict] = []
            aggregated = 0
            seen_aggregated: set[str] = set()
            aggregated_items: list[tuple[str, datetime]] = []
            last_progress_at = time.monotonic()

            for i, code in enumerate(unique_codes, start=1):
                product = products_by_code.get(code)
                if product is None:
                    errors.append({"code": code, "reason": "not found"})
                elif code in seen_aggregated:
                    errors.append({"code": code, "reason": "duplicate code in request"})
                elif product.is_aggregated:
                    errors.append({"code": code, "reason": "already aggregated"})
                else:
                    aggregated_at = datetime.now(timezone.utc)
                    product.is_aggregated = True
                    product.aggregated_at = aggregated_at
                    seen_aggregated.add(code)
                    aggregated_items.append((code, aggregated_at))
                    aggregated += 1

                now = time.monotonic()
                if (
                    i % PROGRESS_EVERY_N == 0
                    or now - last_progress_at >= PROGRESS_EVERY_SECONDS
                ):
                    self.update_state(
                        state="PROGRESS",
                        meta={
                            "current": i,
                            "total": total,
                            "progress": round(i / total * 100),
                        },
                    )
                    last_progress_at = now

            session.commit()
            batch_number = batch.batch_number
    except DBAPIError as exc:
        logger.warning(
            "aggregate_products_batch: transient DB error for batch %s, retry %s/%s: %s",
            batch_id, self.request.retries, self.max_retries, exc,
        )
        raise self.retry(exc=exc, countdown=2**self.request.retries)

    if aggregated_items:
        asyncio.run(_emit_product_aggregated(batch_id, batch_number, aggregated_items))

    logger.info(
        "aggregate_products_batch: batch %s user %s done, aggregated %s/%s, failed %s",
        batch_id, user_id, aggregated, total, total - aggregated,
    )

    return {
        "success": True,
        "total": total,
        "aggregated": aggregated,
        "failed": total - aggregated,
        "errors": errors,
    }
