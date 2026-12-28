from core.exceptions import NotFoundException


class WebhookSubscriptionNotFoundException(NotFoundException):
    def __init__(self, subscription_id: int):
        super().__init__(
            identifier=subscription_id,
            resource="WebhookSubscription",
        )
