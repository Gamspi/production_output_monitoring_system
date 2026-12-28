from fastapi import APIRouter, Query, status

from api.dependencies import WebhookServiceDep
from api.v1.schemas.errors import error_responses
from api.v1.schemas.webhooks import (
    ShowWebhookSubscription,
    WebhookDeliveriesListResponse,
    WebhookSubscriptionCreate,
    WebhookSubscriptionListResponse,
    WebhookSubscriptionUpdate,
)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
    response_model=ShowWebhookSubscription,
)
async def create_webhook_subscription(
    data: WebhookSubscriptionCreate, service: WebhookServiceDep
):
    return await service.create_subscription(data)


@router.get(
    "/",
    response_model=WebhookSubscriptionListResponse,
)
async def get_webhook_subscriptions(
    service: WebhookServiceDep,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    return await service.get_subscriptions_list(limit=limit, offset=offset)


@router.get(
    "/{webhook_id}/deliveries",
    response_model=WebhookDeliveriesListResponse,
    responses=error_responses({404: "Подписка не найдена"}),
)
async def get_webhook_deliveries(
    webhook_id: int,
    service: WebhookServiceDep,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    return await service.get_subscription_deliveries(
        webhook_id, limit=limit, offset=offset
    )


@router.patch(
    "/{subscription_id}",
    response_model=ShowWebhookSubscription,
    responses=error_responses({404: "Подписка не найдена"}),
)
async def update_webhook_subscription(
    subscription_id: int,
    data: WebhookSubscriptionUpdate,
    service: WebhookServiceDep,
):
    return await service.update_subscription(subscription_id, data)


@router.delete(
    "/{subscription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses({404: "Подписка не найдена"}),
)
async def delete_webhook_subscription(subscription_id: int, service: WebhookServiceDep):
    await service.delete_subscription(subscription_id)
