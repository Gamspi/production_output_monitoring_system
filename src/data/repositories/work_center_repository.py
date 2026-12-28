from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from data.models import WorkCenter
from data.repositories.base_repository import BaseRepository


class WorkCenterRepository(BaseRepository[WorkCenter, int]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, WorkCenter)

    async def get_by_identifier(self, identifier: str):
        stmt = select(WorkCenter).where(WorkCenter.identifier == identifier)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()