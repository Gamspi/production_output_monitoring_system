import asyncio
import logging

from api.v1.schemas.webhooks import (
    ShowWebhookSubscription,
    WebhookSubscriptionCreate,
    WebhookSubscriptionListResponse,
    WebhookSubscriptionUpdate,
    WebhookDeliveriesListResponse,
)
from data.repositories.webhook_delivery_repository import WebhookDeliveryRepository
from data.repositories.webhook_subscription_repository import (
    WebhookSubscriptionRepository,
)
from domen.exceptions.webhook_exceptions import WebhookSubscriptionNotFoundException
from domen.mappers.webhook_mapper import WebhookMapper
from tasks.webhooks import send_webhook_delivery

logger = logging.getLogger(__name__)


class WebhookService:
    def __init__(
        self,
        webhook_subscription_repository: WebhookSubscriptionRepository,
        webhook_delivery_repository: WebhookDeliveryRepository,
    ):
        self.webhook_subscription_repository = webhook_subscription_repository
        self.webhook_delivery_repository = webhook_delivery_repository

    async def create_subscription(
        self, data: WebhookSubscriptionCreate
    ) -> ShowWebhookSubscription:
        subscription = await self.webhook_subscription_repository.create(
            url=data.url,
            events=data.events,
            secret_key=data.secret_key,
            retry_count=data.retry_count,
            timeout=data.timeout,
        )
        await self.webhook_subscription_repository.commit()
        logger.info("Created webhook subscription %s", subscription.id)
        return WebhookMapper.to_show_subscription(subscription)

    async def get_subscriptions_list(
        self, limit: int = 100, offset: int = 0
    ) -> WebhookSubscriptionListResponse:
        items = await self.webhook_subscription_repository.get_all(
            limit=limit, offset=offset
        )
        total = await self.webhook_subscription_repository.count()
        return WebhookSubscriptionListResponse(
            items=[WebhookMapper.to_show_subscription(item) for item in items],
            total=total,
        )

    async def get_subscription_deliveries(
        self, subscription_id: int, limit: int = 100, offset: int = 0
    ) -> WebhookDeliveriesListResponse:

        subscription = await self.webhook_subscription_repository.get_by_id(
            subscription_id
        )
        if not subscription:
            raise WebhookSubscriptionNotFoundException(subscription_id=subscription_id)

        items = await self.webhook_delivery_repository.get_all_for_subscription(
            subscription_id, limit=limit, offset=offset
        )
        total = await self.webhook_delivery_repository.count_for_subscription(
            subscription_id
        )
        return WebhookDeliveriesListResponse(
            items=[WebhookMapper.to_show_delivery(item) for item in items],
            total=total,
        )

    async def update_subscription(
        self, subscription_id: int, data: WebhookSubscriptionUpdate
    ) -> ShowWebhookSubscription:
        update_data = data.model_dump(exclude_unset=True)
        subscription = await self.webhook_subscription_repository.update(
            subscription_id, **update_data
        )
        if not subscription:
            logger.warning(
                "Webhook subscription %s not found for update", subscription_id
            )
            raise WebhookSubscriptionNotFoundException(subscription_id=subscription_id)

        await self.webhook_subscription_repository.commit()
        logger.info("Updated webhook subscription %s", subscription_id)
        return WebhookMapper.to_show_subscription(subscription)

    async def delete_subscription(self, subscription_id: int) -> None:
        deleted = await self.webhook_subscription_repository.delete(subscription_id)
        if not deleted:
            logger.warning(
                "Webhook subscription %s not found for delete", subscription_id
            )
            raise WebhookSubscriptionNotFoundException(subscription_id=subscription_id)

        await self.webhook_subscription_repository.commit()
        logger.info("Deleted webhook subscription %s", subscription_id)

    async def emit_event(self, event_type: str, data):
        active_subscriptions = await self.webhook_subscription_repository.get_active_subscriptions_with_event_type(
            event_type=event_type
        )
        deliveries = []
        for subscription in active_subscriptions:
            delivery = await self.webhook_delivery_repository.create(
                subscription_id=subscription.id,
                event_type=event_type,
                payload=data,
                status="pending",
            )
            deliveries.append(delivery)
        await self.webhook_delivery_repository.commit()
        for delivery in deliveries:
            send_webhook_delivery.delay(delivery.id)
