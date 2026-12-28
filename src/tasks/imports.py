import asyncio
import logging
import os
import tempfile
import time

import httpx
from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError

from api.v1.schemas.batches import BatchCreate
from celery_app import celery_app
from tasks.async_resources import task_resources
from data.repositories.batch_repository import BatchRepository
from data.repositories.product_repository import ProductRepository
from data.repositories.webhook_delivery_repository import WebhookDeliveryRepository
from data.repositories.webhook_subscription_repository import (
    WebhookSubscriptionRepository,
)
from data.repositories.work_center_repository import WorkCenterRepository
from core.exceptions import ConflictException
from domen.exceptions.batch_exceptions import BatchNotUniqueException
from domen.services.batch_service import BatchService
from domen.services.webhook_service import WebhookService

logger = logging.getLogger(__name__)

PROGRESS_EVERY_N = 50
PROGRESS_EVERY_SECONDS = 1.0


async def _import_valid_batches(
    parsed: list[tuple[int, BatchCreate]],
) -> tuple[list[int], list[dict]]:
    """
    Проверяет дубликаты в БД и создает партии через BatchService.create_batches
    (переиспользует ту же бизнес-логику, что и POST /batches, вместо
    дублирования get-or-create WorkCenter внутри задачи).

    Возвращает (номера успешно импортированных строк, доп. ошибки).
    """
    async with task_resources() as res:
        async with res.session_maker() as session:
            batch_repository = BatchRepository(session)
            webhook_service = WebhookService(
                webhook_subscription_repository=WebhookSubscriptionRepository(session),
                webhook_delivery_repository=WebhookDeliveryRepository(session),
            )
            service = BatchService(
                batch_repository=batch_repository,
                work_center_repository=WorkCenterRepository(session),
                product_repository=ProductRepository(session),
                cache=res.cache,
                webhook_service=webhook_service,
            )

            pairs = [(b.batch_number, b.batch_date) for _, b in parsed]
            existing_pairs = await batch_repository.get_existing_number_date_pairs(pairs)

            errors: list[dict] = []
            to_create: list[tuple[int, BatchCreate]] = []
            for row_number, batch_data in parsed:
                key = (batch_data.batch_number, batch_data.batch_date)
                if key in existing_pairs:
                    errors.append({"row": row_number, "reason": "batch already exists"})
                    continue
                to_create.append((row_number, batch_data))

            if not to_create:
                return [], errors

            try:
                await service.create_batches([b for _, b in to_create])
            except (BatchNotUniqueException, ConflictException):
                # Гонка: строка прошла проверку выше, но конфликт возник
                # непосредственно при создании (параллельный импорт/запрос).
                # BatchNotUniqueException — от повторной проверки внутри create_batches;
                # ConflictException — от IntegrityError на UniqueConstraint при commit()
                # (более узкое окно гонки, но тоже возможно). Ни то, ни другое не говорит,
                # какая именно строка виновата, поэтому весь оставшийся кусок помечается
                # как неимпортированный.
                for row_number, _ in to_create:
                    errors.append(
                        {"row": row_number, "reason": "conflict on create, retry import"}
                    )
                return [], errors

            return [row_number for row_number, _ in to_create], errors


async def _emit_import_completed(
    total_rows: int, created: int, skipped: int, errors: list[dict]
) -> None:
    async with task_resources() as res:
        async with res.session_maker() as session:
            webhook_service = WebhookService(
                webhook_subscription_repository=WebhookSubscriptionRepository(session),
                webhook_delivery_repository=WebhookDeliveryRepository(session),
            )
            await webhook_service.emit_event(
                event_type="import_completed",
                data={
                    "total_rows": total_rows,
                    "created": created,
                    "skipped": skipped,
                    "errors": errors,
                },
            )


@celery_app.task(bind=True, max_retries=1)
def import_batches_from_file(self, file_url: str, user_id: int | None = None):
    """
    Импорт партий из Excel-файла.

    Скачивает файл по presigned MinIO URL, читает первую строку как заголовки
    (соответствуют алиасам BatchCreate, например "НомерПартии", "ДатаПартии"),
    валидирует каждую строку и создает партии. Битые строки и дубликаты
    (внутри файла или уже существующие в БД) не роняют импорт, а идут в errors.

    Args:
        file_url: Presigned URL файла в бакете "imports"
        user_id: ID пользователя, запустившего импорт. API передаёт поле формы, если клиент его прислал.

    Returns:
        {
            "success": True,
            "total": 100,
            "imported": 95,
            "failed": 5,
            "errors": [{"row": 3, "reason": "..."}],
        }
    """
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as temp:
        tmp_path = temp.name

    workbook = None
    try:
        response = httpx.get(file_url, follow_redirects=True, timeout=60)
        response.raise_for_status()
        with open(tmp_path, "wb") as f:
            f.write(response.content)

        workbook = load_workbook(tmp_path, read_only=True, data_only=True)
        worksheet = workbook.active
        rows = worksheet.iter_rows(values_only=True)
        headers = next(rows, None)

        if not headers:
            logger.warning("import_batches_from_file: empty file, user %s", user_id)
            return {"success": False, "reason": "file is empty"}

        errors: list[dict] = []
        parsed: list[tuple[int, BatchCreate]] = []
        seen_keys: set[tuple[int, object]] = set()
        total_rows = max((worksheet.max_row or 1) - 1, 0)
        last_progress_at = time.monotonic()

        for i, (row_number, row) in enumerate(enumerate(rows, start=2), start=1):
            if row is None or all(value is None for value in row):
                continue

            row_data = dict(zip(headers, row))
            try:
                batch_data = BatchCreate.model_validate(row_data)
            except ValidationError as exc:
                errors.append({"row": row_number, "reason": exc.errors()[0]["msg"]})
            else:
                key = (batch_data.batch_number, batch_data.batch_date)
                if key in seen_keys:
                    errors.append(
                        {"row": row_number, "reason": "duplicate row in file"}
                    )
                else:
                    seen_keys.add(key)
                    parsed.append((row_number, batch_data))

            now = time.monotonic()
            if (
                i % PROGRESS_EVERY_N == 0
                or now - last_progress_at >= PROGRESS_EVERY_SECONDS
            ):
                self.update_state(
                    state="PROGRESS",
                    meta={
                        "current": i,
                        "total": total_rows,
                        "parsed": len(parsed),
                        "failed": len(errors),
                    },
                )
                last_progress_at = now

        total = len(errors) + len(parsed)
        imported = 0

        if parsed:
            try:
                imported_rows, db_errors = asyncio.run(_import_valid_batches(parsed))
                errors.extend(db_errors)
                imported = len(imported_rows)
            except DBAPIError as exc:
                logger.warning(
                    "import_batches_from_file: transient DB error, retry %s/%s: %s",
                    self.request.retries,
                    self.max_retries,
                    exc,
                )
                raise self.retry(exc=exc, countdown=2**self.request.retries)
    finally:
        if workbook is not None:
            workbook.close()
        os.remove(tmp_path)

    logger.info(
        "import_batches_from_file: user %s imported %s/%s batches, failed %s",
        user_id,
        imported,
        total,
        total - imported,
    )

    asyncio.run(
        _emit_import_completed(
            total_rows=total,
            created=imported,
            skipped=total - imported,
            errors=errors,
        )
    )

    return {
        "success": True,
        "total": total,
        "imported": imported,
        "failed": total - imported,
        "errors": errors,
    }
