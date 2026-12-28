from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

WebhookEventType = Literal[
    "batch_created",
    "batch_updated",
    "batch_closed",
    "product_aggregated",
    "report_generated",
    "import_completed",
]


class WebhookSubscriptionCreate(BaseModel):
    url: str
    events: list[WebhookEventType]
    secret_key: str
    retry_count: int = 3
    timeout: int = 10


class WebhookSubscriptionUpdate(BaseModel):
    url: str | None = None
    events: list[WebhookEventType] | None = None
    secret_key: str | None = None
    retry_count: int | None = None
    timeout: int | None = None
    is_active: bool | None = None


class ShowWebhookSubscription(BaseModel):
    id: int
    url: str
    events: list[str]
    is_active: bool
    created_at: datetime

class ShowWebhookDelivery(BaseModel):
    id: int
    event_type: str
    status: str
    attempts: int
    response_status: int | None
    created_at: datetime
    delivered_at: datetime | None
    error_message: str | None


class WebhookSubscriptionListResponse(BaseModel):
    items: list[ShowWebhookSubscription]
    total: int


class WebhookDeliveriesListResponse(BaseModel):
    items: list[ShowWebhookDelivery]
    total: int
