from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.cache.cache import RedisCache, get_cache
from core.database import get_db
from data.repositories.batch_repository import BatchRepository
from data.repositories.product_repository import ProductRepository
from data.repositories.webhook_delivery_repository import WebhookDeliveryRepository
from data.repositories.webhook_subscription_repository import (
    WebhookSubscriptionRepository,
)
from data.repositories.work_center_repository import WorkCenterRepository
from domen.services.analytics_service import AnalyticsService
from domen.services.batch_service import BatchService
from domen.services.product_service import ProductService
from domen.services.webhook_service import WebhookService


async def get_batch_repository(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> BatchRepository:
    return BatchRepository(session=db)


async def get_work_center_repository(
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return WorkCenterRepository(session=db)


async def get_batch_service(
    batch_repository: Annotated[BatchRepository, Depends(get_batch_repository)],
    work_center_repository: Annotated[
        WorkCenterRepository, Depends(get_work_center_repository)
    ],
    product_repository: Annotated[ProductRepository, Depends(get_product_repository)],
    cache: Annotated[RedisCache, Depends(get_cache)],
        webhook_service: WebhookServiceDep
) -> BatchService:
    return BatchService(
        batch_repository=batch_repository,
        work_center_repository=work_center_repository,
        product_repository=product_repository,
        cache=cache,
        webhook_service=webhook_service
    )


async def get_product_repository(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProductRepository:
    return ProductRepository(session=db)


async def get_product_service(
    product_repository: Annotated[ProductRepository, Depends(get_product_repository)],
    batch_repository: Annotated[BatchRepository, Depends(get_batch_repository)],
    cache: Annotated[RedisCache, Depends(get_cache)],
) -> ProductService:
    return ProductService(
        product_repository=product_repository,
        batch_repository=batch_repository,
        cache=cache,
    )


async def get_webhook_subscription_repository(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WebhookSubscriptionRepository:
    return WebhookSubscriptionRepository(session=db)


async def get_webhook_deliver_repository(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WebhookDeliveryRepository:
    return WebhookDeliveryRepository(session=db)


async def get_webhook_service(
    webhook_subscription_repository: Annotated[
        WebhookSubscriptionRepository, Depends(get_webhook_subscription_repository)
    ],
    webhook_deliver_repository: Annotated[
        WebhookDeliveryRepository, Depends(get_webhook_deliver_repository)
    ],
) -> WebhookService:
    return WebhookService(
        webhook_subscription_repository=webhook_subscription_repository,
        webhook_delivery_repository=webhook_deliver_repository,
    )


async def get_analytics_service(
    batch_repository: Annotated[BatchRepository, Depends(get_batch_repository)],
    product_repository: Annotated[ProductRepository, Depends(get_product_repository)],
) -> AnalyticsService:
    return AnalyticsService(
        batch_repository=batch_repository,
        product_repository=product_repository,
    )


DbSessionDep = Annotated[AsyncSession, Depends(get_db)]
BatchServiceDep = Annotated[BatchService, Depends(get_batch_service)]
ProductServiceDep = Annotated[ProductService, Depends(get_product_service)]
WebhookServiceDep = Annotated[WebhookService, Depends(get_webhook_service)]
AnalyticsServiceDep = Annotated[AnalyticsService, Depends(get_analytics_service)]
