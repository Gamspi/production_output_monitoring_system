from sqlalchemy import (
    UniqueConstraint,
    Index,
    Integer,
    Boolean,
    DateTime,
    func,
    String,
    ForeignKey,
    Date,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime, date
from typing import TYPE_CHECKING
from core.database import Base

if TYPE_CHECKING:
    from data.models.product import Product
    from data.models.work_center import WorkCenter


class Batch(Base):
    __tablename__ = "batches"

    id: Mapped[int] = mapped_column(
        Integer(),
        primary_key=True,
        autoincrement=True,
    )

    is_closed: Mapped[bool] = mapped_column(
        Boolean(),
        default=False,
    )

    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    task_description: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    work_center_id: Mapped[int] = mapped_column(
        ForeignKey("work_centers.id"),
        nullable=False,
    )

    shift: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    team: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    batch_number: Mapped[int] = mapped_column(
        Integer(),
        nullable=False,
        index=True,
    )

    batch_date: Mapped[date] = mapped_column(
        Date(),
        index=True,
        nullable=False,
    )

    nomenclature: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    ekn_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    shift_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    shift_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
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

    work_center: Mapped["WorkCenter"] = relationship(
        "WorkCenter", back_populates="batches"
    )

    products: Mapped[list["Product"]] = relationship("Product", back_populates="batch")

    __table_args__ = (
        UniqueConstraint("batch_number", "batch_date", name="uq_batch_number_date"),
        Index("idx_batch_closed", "is_closed"),
        Index("idx_batch_shift_times", "shift_start", "shift_end"),
    )
