from sqlalchemy import func, select, any_
from sqlalchemy.ext.asyncio import AsyncSession

from data.models.webhook.webhook_subscription import WebhookSubscription
from data.repositories.base_repository import BaseRepository


class WebhookSubscriptionRepository(BaseRepository[WebhookSubscription, int]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, WebhookSubscription)

    async def count(self) -> int:
        total_result = await self.session.execute(
            select(func.count()).select_from(self.model)
        )
        return total_result.scalar_one()

    async def get_active_subscriptions_with_event_type(
        self, event_type: str
    ) -> list[WebhookSubscription]:
        stmt = select(self.model).where(
            self.model.is_active.is_(True),
            any_(self.model.events) == event_type,
        )
        result = await self.session.execute(stmt)

        return list(result.scalars().all())
