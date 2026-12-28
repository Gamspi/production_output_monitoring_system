from datetime import date, datetime
from typing import Literal, Sequence

from sqlalchemy import Row, select, tuple_, func, distinct
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import functions

from data.models import Batch, WorkCenter, Product
from data.repositories.base_repository import BaseRepository


class BatchRepository(BaseRepository[Batch, int]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, Batch)

    async def get_batch_by_id_with_products(self, batch_id: int) -> Batch | None:
        stmt = (
            select(Batch)
            .where(Batch.id == batch_id)
            .options(selectinload(Batch.products))
        )
        result = await self.session.execute(stmt)
        return result.scalars().one_or_none()

    async def create_list(self, batches: list[dict]) -> list[Batch]:
        models = [self.model(**batch) for batch in batches]
        self.session.add_all(models)
        await self.session.flush()
        return models

    async def update_is_closed(
        self, batch_id, is_closed: bool, team: str | None = None
    ) -> Batch | None:
        batch = await self.get_by_id(batch_id)
        if batch is None:
            return None
        if not is_closed:
            closed_at = None
        elif batch.is_closed:
            closed_at = batch.closed_at
        else:
            closed_at = functions.now()
        fields: dict = {"is_closed": is_closed, "closed_at": closed_at}
        if team is not None:
            fields["team"] = team
        return await self.update(model_id=batch_id, **fields)

    async def get_existing_number_date_pairs(
        self, pairs: list[tuple[int, date]]
    ) -> set[tuple[int, date]]:
        stmt = select(Batch.batch_number, Batch.batch_date).where(
            tuple_(Batch.batch_number, Batch.batch_date).in_(pairs)
        )
        result = await self.session.execute(stmt)
        return {(row.batch_number, row.batch_date) for row in result.all()}

    async def get_all_by_filter(
        self,
        limit: int = 20,
        offset: int = 0,
        is_closed: bool | None = None,
        shift: str | None = None,
        work_center_id: str | None = None,
        batch_date: date | None = None,
        batch_number: int | None = None,
    ):
        filters = []
        stmt = select(Batch)

        if is_closed is not None:
            filters.append(Batch.is_closed == is_closed)
        if shift is not None:
            filters.append(Batch.shift == shift)
        if work_center_id is not None:
            stmt = stmt.join(Batch.work_center)
            filters.append(WorkCenter.identifier == work_center_id)
        if batch_date is not None:
            filters.append(Batch.batch_date == batch_date)
        if batch_number is not None:
            filters.append(Batch.batch_number == batch_number)

        stmt = stmt.where(*filters).limit(limit).offset(offset)

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count(
        self,
        is_today: bool = False,
        status: Literal["active", "closed"] | None = None,
    ) -> int:
        stmt = select(func.count()).select_from(self.model)
        match status:
            case "active":
                stmt = stmt.where(self.model.is_closed.is_(False))
            case "closed":
                stmt = stmt.where(self.model.is_closed.is_(True))

        if is_today:
            # Закрытые сегодня считаем по closed_at, остальные по created_at
            date_column = (
                self.model.closed_at if status == "closed" else self.model.created_at
            )
            stmt = stmt.where(date_column >= func.current_date())

        result = await self.session.execute(stmt)
        return result.scalar_one()

    async def get_shift_statistics(self) -> Sequence[Row]:
        stmt = (
            select(
                self.model.shift,
                func.count(distinct(self.model.id)).label("batches"),
                func.count(Product.id).label("products"),
                func.count(Product.id)
                .filter(Product.is_aggregated.is_(True))
                .label("aggregated"),
            )
            .outerjoin(Product, Product.batch_id == self.model.id)
            .group_by(self.model.shift)
        )

        result = await self.session.execute(stmt)

        return result.all()

    async def get_top_work_centers(self, limit: int = 10) -> Sequence[Row]:
        products_count = func.count(Product.id).label("products_count")
        stmt = (
            select(
                WorkCenter.identifier,
                WorkCenter.name,
                func.count(distinct(Batch.id)).label("batches_count"),
                products_count,
                func.count(Product.id)
                .filter(Product.is_aggregated.is_(True))
                .label("aggregated_count"),
            )
            .select_from(WorkCenter)
            .join(Batch, Batch.work_center_id == WorkCenter.id)
            .outerjoin(Product, Product.batch_id == Batch.id)
            .group_by(WorkCenter.id, WorkCenter.identifier, WorkCenter.name)
            .order_by(products_count.desc())
            .limit(limit)
        )

        result = await self.session.execute(stmt)
        return result.all()

    async def get_comparison_stats(self, batch_ids: list[int]) -> Sequence[Row]:
        stmt = (
            select(
                self.model.id,
                self.model.batch_number,
                self.model.shift_start,
                self.model.shift_end,
                func.count(Product.id).label("total_products"),
                func.count(Product.id)
                .filter(Product.is_aggregated.is_(True))
                .label("aggregated"),
            )
            .select_from(self.model)
            .outerjoin(Product, Product.batch_id == self.model.id)
            .where(self.model.id.in_(batch_ids))
            .group_by(self.model.id)
        )

        result = await self.session.execute(stmt)
        return result.all()
