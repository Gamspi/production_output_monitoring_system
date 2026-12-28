from api.v1.schemas.webhooks import ShowWebhookSubscription, ShowWebhookDelivery
from data.models import WebhookDelivery
from data.models.webhook.webhook_subscription import WebhookSubscription


class WebhookMapper:
    @staticmethod
    def to_show_subscription(
        subscription: WebhookSubscription,
    ) -> ShowWebhookSubscription:
        return ShowWebhookSubscription(
            id=subscription.id,
            url=subscription.url,
            events=subscription.events,
            is_active=subscription.is_active,
            created_at=subscription.created_at,
        )

    @staticmethod
    def to_show_delivery(
        delivery: WebhookDelivery,
    ) -> ShowWebhookDelivery:
        return ShowWebhookDelivery(
            id=delivery.id,
            event_type=delivery.event_type,
            status=delivery.status,
            attempts=delivery.attempts,
            response_status=delivery.response_status,
            created_at=delivery.created_at,
            delivered_at=delivery.delivered_at,
            error_message=delivery.error_message,
        )
