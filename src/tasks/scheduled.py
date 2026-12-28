import asyncio
import logging
from datetime import datetime, timedelta, timezone

from minio.error import S3Error
from sqlalchemy import and_, or_, select, update
from sqlalchemy.sql import functions

from celery_app import celery_app
from core.cache.cache_keys import CachePrefix
from core.database import get_sync_db
from data.models import Batch, WebhookDelivery, WebhookSubscription
from data.repositories.batch_repository import BatchRepository
from data.repositories.product_repository import ProductRepository
from domen.services.analytics_service import DASHBOARD_STATS_TTL, AnalyticsService
from storage.minio_service import get_minio_service
from tasks.async_resources import task_resources
from tasks.webhooks import send_webhook_delivery

logger = logging.getLogger(__name__)

CLEANUP_BUCKETS = ("reports", "exports", "imports")
FILE_RETENTION = timedelta(days=30)
WEBHOOK_RETRY_WINDOW = timedelta(hours=24)
WEBHOOK_STUCK_AFTER = timedelta(hours=1)


async def _invalidate_closed_batches_cache(batch_ids: list[int]) -> None:
    """
    Дублирует инвалидацию из BatchService.update_batch: закрытие батчей здесь
    идёт напрямую через UPDATE, минуя сервис, поэтому кэш не чистится сам.
    """
    async with task_resources() as res:
        cache = res.cache
        keys = [cache.cache_key(CachePrefix.DASHBOARD_STATS)]
        for batch_id in batch_ids:
            keys.append(cache.cache_key(CachePrefix.BATCH_DETAIL, batch_id))
            keys.append(cache.cache_key(CachePrefix.BATCH_STATISTICS, batch_id))

        await cache.delete_many(*keys)
        await cache.delete_pattern(f"{CachePrefix.BATCH_LIST}:*")


@celery_app.task
def auto_close_expired_batches():
    """
    Периодическая задача: закрывает партии, у которых истекла смена
    (shift_end < now()), но они всё ещё не закрыты.

    Один batch UPDATE ... RETURNING id вместо построчного SELECT + цикл
    UPDATE — на большом количестве партий построчный вариант создаёт
    N отдельных транзакций и лишнюю нагрузку на БД без необходимости.

    Returns:
        {"success": True, "closed": 3}
    """
    with get_sync_db() as session:
        stmt = (
            update(Batch)
            .where(Batch.shift_end < functions.now(), Batch.is_closed.is_(False))
            .values(is_closed=True, closed_at=functions.now())
            .returning(Batch.id)
        )
        closed_ids = [row[0] for row in session.execute(stmt)]
        session.commit()

    if closed_ids:
        asyncio.run(_invalidate_closed_batches_cache(closed_ids))

    logger.info("auto_close_expired_batches: closed %d batches", len(closed_ids))

    return {"success": True, "closed": len(closed_ids)}


@celery_app.task
def cleanup_old_files():
    """
    Удаляет из бакетов reports/exports/imports файлы старше 30 дней.

    30-дневный срок — независимый от `expires_at` presigned-ссылки на отчёт
    (этап 4): та ссылка ограничивает жизнь самого URL, а не объекта в MinIO,
    поэтому здесь считаем возраст объекта отдельно, по `last_modified`.

    Ошибка удаления одного файла не прерывает очистку остальных — собирается
    в errors и логируется.

    Returns:
        {"success": True, "deleted": 12, "errors": [{"bucket": ..., "object": ..., "reason": ...}]}
    """
    minio_service = get_minio_service()
    cutoff = datetime.now(timezone.utc) - FILE_RETENTION

    deleted = 0
    errors: list[dict] = []

    for bucket in CLEANUP_BUCKETS:
        for obj in minio_service.list_files(bucket):
            if obj.last_modified is None or obj.last_modified >= cutoff:
                continue
            try:
                minio_service.delete_file(bucket, obj.object_name)
                deleted += 1
            except S3Error as exc:
                logger.warning(
                    "cleanup_old_files: failed to delete %s/%s: %s",
                    bucket,
                    obj.object_name,
                    exc,
                )
                errors.append(
                    {"bucket": bucket, "object": obj.object_name, "reason": str(exc)}
                )

    logger.info(
        "cleanup_old_files: deleted %d files, %d errors", deleted, len(errors)
    )

    return {"success": True, "deleted": deleted, "errors": errors}


async def _refresh_dashboard_cache() -> str:
    # Ресурсы — через task_resources (новый event loop на каждый запуск задачи)
    async with task_resources() as res:
        async with res.session_maker() as session:
            service = AnalyticsService(
                batch_repository=BatchRepository(session),
                product_repository=ProductRepository(session),
            )
            # __wrapped__ — метод без @cached: иначе вернулось бы старое значение
            # из кэша, а нам нужен принудительный пересчёт.
            result = await AnalyticsService.get_dashboard_statistics.__wrapped__(
                service
            )
        # Тот же ключ, что считает декоратор для вызова без аргументов
        await res.cache.set(
            res.cache.cache_key(CachePrefix.DASHBOARD_STATS),
            result,
            DASHBOARD_STATS_TTL,
        )
        return result.cached_at.isoformat()


@celery_app.task
def update_cached_statistics():
    """
    Периодическая задача: прогревает кэш дашборда — принудительно пересчитывает
    статистику и записывает в Redis под тем же ключом и с тем же TTL, что и
    @cached в AnalyticsService.get_dashboard_statistics.

    Returns:
        {"success": True, "cached_at": "2026-01-01T12:00:00+00:00"}
    """
    cached_at = asyncio.run(_refresh_dashboard_cache())

    logger.info("update_cached_statistics: dashboard cache updated at %s", cached_at)

    return {"success": True, "cached_at": cached_at}


@celery_app.task
def retry_failed_webhooks():
    """
    Повторная отправка неудачных webhook delivery (каждые 15 минут).

    Берёт доставки активных подписок, созданные за последние 24 часа:
    - failed — сбрасывает attempts=0, status=pending и запускает новый цикл
      ретраев send_webhook_delivery с exponential backoff;
    - pending старше 1 часа — считаются зависшими (воркер упал, сообщение
      потерялось), ставятся в очередь повторно как есть.
    Времени последней попытки в модели нет, поэтому «зависание» меряется
    по created_at; при очень большом retry_count возможен лишний повтор.

    Returns:
        {"success": True, "failed": 2, "stuck": 1}
    """
    now = datetime.now(timezone.utc)
    stmt = (
        select(WebhookDelivery)
        .join(WebhookDelivery.subscription)
        .where(
            WebhookSubscription.is_active.is_(True),
            WebhookDelivery.created_at >= now - WEBHOOK_RETRY_WINDOW,
            or_(
                WebhookDelivery.status == "failed",
                and_(
                    WebhookDelivery.status == "pending",
                    WebhookDelivery.created_at < now - WEBHOOK_STUCK_AFTER,
                ),
            ),
        )
    )
    with get_sync_db() as session:
        deliveries = session.scalars(stmt).all()
        failed_count = 0
        for delivery in deliveries:
            if delivery.status == "failed":
                delivery.status = "pending"
                delivery.attempts = 0
                delivery.error_message = None
                failed_count += 1
        delivery_ids = [d.id for d in deliveries]
        session.commit()

    # Ставим в очередь только после commit, иначе воркер может прочитать
    # ещё не сброшенные attempts/status.
    for delivery_id in delivery_ids:
        send_webhook_delivery.delay(delivery_id)

    stuck_count = len(delivery_ids) - failed_count
    logger.info(
        "retry_failed_webhooks: requeued %d failed, %d stuck", failed_count, stuck_count
    )
    return {"success": True, "failed": failed_count, "stuck": stuck_count}
