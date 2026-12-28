import typing
from datetime import datetime
from typing import Literal

from sqlalchemy import ForeignKey, String, JSON, Integer, DateTime, func, Index, Text
from sqlalchemy.orm import mapped_column, Mapped, relationship

from core.database import Base

if typing.TYPE_CHECKING:
    from data.models.webhook.webhook_subscription import WebhookSubscription


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        autoincrement=True,
    )

    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("webhook_subscriptions.id"),
    )

    event_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    payload: Mapped[dict] = mapped_column(
        JSON(),
        nullable=False,
    )

    status: Mapped[Literal["pending", "success", "failed"]] = mapped_column(
        String(7),
        nullable=False,
    )

    attempts: Mapped[int] = mapped_column(
        Integer(),
        default=0,
    )

    response_status: Mapped[int | None] = mapped_column(
        Integer(),
        nullable=True,
    )

    response_body: Mapped[str | None] = mapped_column(
        Text(),
        nullable=True,
    )

    error_message: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    subscription: Mapped["WebhookSubscription"] = relationship(
        "WebhookSubscription", back_populates="deliveries"
    )

    __table_args__ = (Index("idx_subscription_status", "subscription_id", "status"),)
