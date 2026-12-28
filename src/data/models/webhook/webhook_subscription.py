import typing
from datetime import datetime

from sqlalchemy import (
    Integer,
    func,
    DateTime,
    Boolean,
    String,
    ARRAY,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base

if typing.TYPE_CHECKING:
    from data.models.webhook.webhook_delivery import WebhookDelivery


class WebhookSubscription(Base):
    __tablename__ = "webhook_subscriptions"

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        autoincrement=True,
    )

    url: Mapped[str] = mapped_column(
        String(2048),
        nullable=False,
    )

    events: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)),
        nullable=False,
    )

    secret_key: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean(),
        default=True,
    )

    retry_count: Mapped[int] = mapped_column(
        Integer(),
        default=3,
    )

    timeout: Mapped[int] = mapped_column(
        Integer(),
        default=10,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    deliveries: Mapped[list["WebhookDelivery"]] = relationship(
        "WebhookDelivery",
        back_populates="subscription",
        cascade="all, delete-orphan",
    )
