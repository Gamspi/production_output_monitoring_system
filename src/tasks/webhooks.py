import json
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from celery_app import celery_app
from core.database import get_sync_db
from data.models import WebhookDelivery
from utils.hmac_utils import sign_payload


def webhook_retry_countdown(attempts: int) -> int:
    return 2**attempts * 10


@celery_app.task(bind=True, max_retries=100)
def send_webhook_delivery(self, delivery_id: int):
    stmt = (
        select(WebhookDelivery)
        .where(WebhookDelivery.id == delivery_id)
        .options(joinedload(WebhookDelivery.subscription))
    )

    with get_sync_db() as session:
        delivery = session.scalars(stmt).one()
        subscription = delivery.subscription

        payload_bytes = json.dumps(
            delivery.payload, sort_keys=True, separators=(",", ":")
        ).encode()
        signature = sign_payload(payload_bytes, subscription.secret_key)

        try:
            with httpx.Client(timeout=subscription.timeout) as client:
                response = client.post(
                    subscription.url,
                    content=payload_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "X-Webhook-Signature": f"sha256={signature}",
                    },
                )

            if 200 <= response.status_code < 300:
                delivery.status = "success"
                delivery.response_status = response.status_code
                delivery.response_body = response.text[:1000]
                delivery.delivered_at = datetime.now(timezone.utc)
                session.commit()
                return

            error_message = f"HTTP {response.status_code}"
        except httpx.HTTPError as exc:
            error_message = str(exc)

        delivery.attempts += 1

        if delivery.attempts < subscription.retry_count:
            session.commit()
            raise self.retry(countdown=webhook_retry_countdown(delivery.attempts))

        delivery.status = "failed"
        delivery.error_message = error_message
        session.commit()
