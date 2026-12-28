from typing import Sequence

from sqlalchemy import select, exists, func
from sqlalchemy.ext.asyncio import AsyncSession

from data.models import Product
from data.repositories.base_repository import BaseRepository


class ProductRepository(BaseRepository[Product, int]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, Product)

    async def check_is_unique_code(self, code: str) -> bool:
        stmt = select(exists().where(self.model.unique_code == code))
        result = await self.session.execute(stmt)
        return not result.scalars().first()

    async def count_stats(
        self, *, batch_id: int | None = None, is_today: bool = False
    ) -> tuple[int, int]:
        """Возвращает (всего продукции, агрегировано).

        Без is_today считает по всей продукции (опционально одной партии).
        С is_today: всего - созданная сегодня, агрегировано - агрегированная сегодня
        (по aggregated_at, продукт мог быть создан раньше).
        """
        aggregated_filter = self.model.is_aggregated.is_(True)
        if is_today:
            today = func.current_date()
            total_col = func.count().filter(self.model.created_at >= today)
            aggregated_col = func.count().filter(
                aggregated_filter, self.model.aggregated_at >= today
            )
        else:
            total_col = func.count()
            aggregated_col = func.count().filter(aggregated_filter)

        stmt = select(total_col, aggregated_col).select_from(self.model)

        if batch_id is not None:
            stmt = stmt.where(self.model.batch_id == batch_id)

        result = await self.session.execute(stmt)
        total, aggregated = result.one()
        return total, aggregated

    async def get_products_by_batch_and_codes(
        self, batch_id: int, codes: list[str]
    ) -> Sequence[Product]:
        stmt = select(self.model).where(
            self.model.unique_code.in_(codes), self.model.batch_id == batch_id
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()
