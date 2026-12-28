from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from data.models import WebhookDelivery
from data.repositories.base_repository import BaseRepository


class WebhookDeliveryRepository(BaseRepository[WebhookDelivery, int]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, WebhookDelivery)

    async def count_for_subscription(self, subscription_id: int) -> int:
        total_result = await self.session.execute(
            select(func.count())
            .select_from(self.model)
            .where(self.model.subscription_id == subscription_id)
        )
        return total_result.scalar_one()

    async def get_all_for_subscription(
        self,
        subscription_id: int,
        limit: int = 100,
        offset: int = 0,
    ) -> list[WebhookDelivery]:
        stmt = (
            select(self.model)
            .where(self.model.subscription_id == subscription_id)
            .order_by(self.model.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items_result = await self.session.execute(stmt)
        return list(items_result.scalars().all())
