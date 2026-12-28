import csv
import logging
import os
import tempfile
from datetime import date, datetime, timezone
from typing import Literal

from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.orm import contains_eager

from celery_app import celery_app
from core.database import get_sync_db
from data.models import Batch, WorkCenter
from storage.minio_service import get_minio_service

logger = logging.getLogger(__name__)

EXPIRES_DAYS = 7

EXPORT_HEADERS = [
    "НомерПартии",
    "ДатаПартии",
    "СтатусЗакрытия",
    "РабочийЦентр",
    "ИдентификаторРЦ",
    "Смена",
    "Бригада",
    "Номенклатура",
    "КодЕКН",
    "ПредставлениеЗаданияНаСмену",
    "ДатаВремяНачалаСмены",
    "ДатаВремяОкончанияСмены",
]


def _batch_row(batch: Batch) -> list:
    return [
        batch.batch_number,
        batch.batch_date.isoformat(),
        "Да" if batch.is_closed else "Нет",
        batch.work_center.name,
        batch.work_center.identifier,
        batch.shift,
        batch.team,
        batch.nomenclature,
        batch.ekn_code,
        batch.task_description,
        batch.shift_start.isoformat(),
        batch.shift_end.isoformat(),
    ]


@celery_app.task
def export_batches_to_file(filters: dict, file_format: Literal["excel", "csv"] = "excel"):
    """
    Экспорт партий в файл по фильтрам.

    Args:
        filters: {
            "is_closed": bool | None,
            "date_from": "YYYY-MM-DD" | None,
            "date_to": "YYYY-MM-DD" | None,
            "work_center_id": str | None,
            "shift": str | None,
            "batch_number": int | None,
        }
        file_format: "excel" или "csv"

    Returns:
        {"success": True, "file_url": ..., "file_name": ..., "total_batches": N}
    """
    filters = filters or {}

    stmt = (
        select(Batch)
        .join(Batch.work_center)
        .options(contains_eager(Batch.work_center))
    )

    is_closed = filters.get("is_closed")
    if is_closed is not None:
        stmt = stmt.where(Batch.is_closed == is_closed)

    date_from = filters.get("date_from")
    if date_from is not None:
        if isinstance(date_from, str):
            date_from = date.fromisoformat(date_from)
        stmt = stmt.where(Batch.batch_date >= date_from)

    date_to = filters.get("date_to")
    if date_to is not None:
        if isinstance(date_to, str):
            date_to = date.fromisoformat(date_to)
        stmt = stmt.where(Batch.batch_date <= date_to)

    work_center_id = filters.get("work_center_id")
    if work_center_id is not None:
        stmt = stmt.where(WorkCenter.identifier == work_center_id)

    shift = filters.get("shift")
    if shift is not None:
        stmt = stmt.where(Batch.shift == shift)

    batch_number = filters.get("batch_number")
    if batch_number is not None:
        stmt = stmt.where(Batch.batch_number == batch_number)

    with get_sync_db() as session:
        batches = list(session.scalars(stmt).all())

    ext = ".xlsx" if file_format == "excel" else ".csv"

    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as temp:
        tmp_path = temp.name

    try:
        if file_format == "excel":
            wb = Workbook()
            ws: Worksheet = wb.active
            ws.title = "Партии"
            ws.append(EXPORT_HEADERS)
            for batch in batches:
                ws.append(_batch_row(batch))
            wb.save(tmp_path)
        else:
            with open(tmp_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(EXPORT_HEADERS)
                for batch in batches:
                    writer.writerow(_batch_row(batch))

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        object_name = f"batches_export_{timestamp}{ext}"

        minio_service = get_minio_service()
        file_url = minio_service.upload_file(
            bucket="exports",
            file_path=tmp_path,
            object_name=object_name,
            expires_days=EXPIRES_DAYS,
        )
    finally:
        os.remove(tmp_path)

    logger.info("export_batches_to_file: exported %s batches to %s", len(batches), object_name)

    return {
        "success": True,
        "file_url": file_url,
        "file_name": object_name,
        "total_batches": len(batches),
    }
