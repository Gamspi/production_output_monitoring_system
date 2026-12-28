import asyncio
import os.path
import smtplib
from email.message import EmailMessage
from pathlib import Path
import tempfile

from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import joinedload

from celery_app import celery_app
from typing import Literal

from core.config import get_mail_settings
from core.database import get_sync_db
from tasks.async_resources import task_resources
from data.models import Batch
from data.repositories.webhook_delivery_repository import WebhookDeliveryRepository
from data.repositories.webhook_subscription_repository import (
    WebhookSubscriptionRepository,
)
from domen.mappers.analitics_mapper import AnalyticMapper
from domen.services.webhook_service import WebhookService
from openpyxl import Workbook
from datetime import datetime, timezone, timedelta
from fpdf import FPDF
from storage.minio_service import get_minio_service
import logging

logger = logging.getLogger(__name__)

FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "roboto.ttf"


async def _emit_report_generated(
    batch_id: int, report_type: str, file_url: str, expires_at: str
) -> None:
    async with task_resources() as res:
        async with res.session_maker() as session:
            webhook_service = WebhookService(
                webhook_subscription_repository=WebhookSubscriptionRepository(session),
                webhook_delivery_repository=WebhookDeliveryRepository(session),
            )
            await webhook_service.emit_event(
                event_type="report_generated",
                data={
                    "batch_id": batch_id,
                    "report_type": report_type,
                    "file_url": file_url,
                    "expires_at": expires_at,
                },
            )


def _excel_dt(value: datetime | None) -> datetime | str:
    """Excel не поддерживает tz-aware datetime: отбрасываем tzinfo."""
    if value is None:
        return "-"
    return value.replace(tzinfo=None)


def send_report_email(
    to: str,
    *,
    batch_id: int,
    file_name: str,
    file_url: str,
    expires_at: str,
) -> None:
    """Уведомление со ссылкой на отчёт. Вызывается только если адрес передан."""
    mail = get_mail_settings()
    message = EmailMessage()
    message["Subject"] = f"Отчёт по партии {batch_id}"
    message["From"] = mail.SMTP_FROM
    message["To"] = to
    message.set_content(
        "\n".join(
            [
                "Отчёт по партии готов.",
                f"Файл: {file_name}",
                f"Ссылка: {file_url}",
                f"Ссылка действует до: {expires_at}",
            ]
        )
    )
    with smtplib.SMTP(mail.SMTP_HOST, mail.SMTP_PORT, timeout=10) as smtp:
        if mail.SMTP_STARTTLS:
            smtp.starttls()
        if mail.SMTP_USER:
            smtp.login(mail.SMTP_USER, mail.SMTP_PASSWORD)
        smtp.send_message(message)
    logger.info("report email sent to %s for batch %s", to, batch_id)


def _draw_aggregation_chart(pdf: FPDF, aggregated_at_points: list[datetime]) -> None:
    """
    Рисует линейный график кумулятивной агрегации по времени примитивами fpdf2
    (matplotlib/аналоги в зависимостях проекта нет): по X — время аггрегации,
    по Y — накопленное количество аггрегированной продукции.
    """
    margin_left = 25
    margin_right = 15
    chart_width = pdf.w - margin_left - margin_right
    chart_height = 100
    top_y = pdf.get_y() + 5
    bottom_y = top_y + chart_height

    x_min = aggregated_at_points[0].timestamp()
    x_max = aggregated_at_points[-1].timestamp()
    y_max = len(aggregated_at_points)

    def to_point(index: int, at: datetime) -> tuple[float, float]:
        x_ratio = (at.timestamp() - x_min) / (x_max - x_min) if x_max > x_min else 0
        px = margin_left + x_ratio * chart_width
        py = bottom_y - (index / y_max) * chart_height
        return px, py

    pdf.set_draw_color(0, 0, 0)
    pdf.set_line_width(0.3)
    pdf.line(margin_left, top_y, margin_left, bottom_y)
    pdf.line(margin_left, bottom_y, margin_left + chart_width, bottom_y)

    pdf.set_draw_color(30, 100, 200)
    pdf.set_line_width(0.5)
    prev_point = to_point(0, aggregated_at_points[0])
    for index, at in enumerate(aggregated_at_points[1:], start=1):
        point = to_point(index, at)
        pdf.line(prev_point[0], prev_point[1], point[0], point[1])
        prev_point = point

    pdf.set_font("roboto", size=8)
    pdf.text(margin_left - 8, top_y + 2, str(y_max))
    pdf.text(margin_left - 5, bottom_y, "0")
    pdf.text(margin_left, bottom_y + 5, aggregated_at_points[0].strftime("%d.%m %H:%M"))
    last_label = aggregated_at_points[-1].strftime("%d.%m %H:%M")
    pdf.text(
        margin_left + chart_width - pdf.get_string_width(last_label),
        bottom_y + 5,
        last_label,
    )
    pdf.set_y(bottom_y + 12)


@celery_app.task(bind=True, max_retries=3)
def generate_batch_report(
    self,
    batch_id: int,
    file_format: Literal["excel", "pdf"] = "excel",
    user_email: str | None = None,
):
    """
    Генерация детального отчета по партии.

    Создает Excel/PDF файл со следующей информацией:
    - Основные данные партии
    - Список всей продукции (аггрегированной и нет)
    - Статистика аггрегации
    - График аггрегации по времени (для PDF)
    - Информация о бригаде и смене

    Args:
        batch_id: ID партии
        file_format: "excel" или "pdf"
        user_email: Email для отправки уведомления (опционально)

    Returns:
        {
            "success": True,
            "file_url": "https://minio.local/reports/batch_123_report.xlsx",
            "file_name": "batch_123_report.xlsx",
            "file_size": 152400,  # bytes
            "expires_at": "2024-02-07T00:00:00Z"
        }
    """

    EXPIRES_DAYS = 7

    try:

        with get_sync_db() as session:
            stmt = (
                select(Batch)
                .options(
                    joinedload(Batch.products),
                    joinedload(Batch.work_center),
                )
                .where(Batch.id == batch_id)
            )
            batch = session.scalars(stmt).unique().one_or_none()
            if batch is None:
                return {
                    "success": False,
                    "reason": f"batch {batch_id} not found",
                }
            info_rows = [
                ("Номер партии", batch.batch_number),
                ("Дата партии", batch.batch_date.isoformat()),
                ("Статус", "Закрыта" if batch.is_closed else "Открыта"),
                ("Рабочий центр", batch.work_center.name),
                ("Смена", batch.shift),
                ("Бригада", batch.team),
                ("Номенклатура", batch.nomenclature),
                ("Начало смены", str(batch.shift_start)),
                ("Окончание смены", str(batch.shift_end)),
            ]

            sorted_products = sorted(batch.products, key=lambda x: x.id)

            aggregated_sum = sum(
                [1 for product in sorted_products if product.is_aggregated]
            )

            products_length = len(batch.products)
            products_left = products_length - aggregated_sum
            percent = (
                round(aggregated_sum / products_length * 100)
                if products_length > 0
                else 0
            )
            # Та же формула, что GET /batches/{id}/statistics: aggregated / elapsed_hours.
            middle_speed = AnalyticMapper.to_batch_statistics(
                batch=batch,
                total_products=products_length,
                aggregated=aggregated_sum,
                now=datetime.now(timezone.utc),
            ).timeline.products_per_hour

            statistic_info = (
                ("Всего продукции", products_length),
                ("Аггрегировано", aggregated_sum),
                ("Осталось", products_left),
                ("Процент выполнения", percent),
                ("Средняя скорость", middle_speed),
            )

            if file_format == "excel":
                ext = ".xlsx"
                wb = Workbook()
                info_ws: Worksheet = wb.active
                info_ws.title = "Информация о партии"
                info_columns_width = [
                    ("A", 15),
                    ("B", 50),
                ]
                for col_name, width in info_columns_width:
                    info_ws.column_dimensions[col_name].width = width

                for label, value in info_rows:
                    info_ws.append([label, value])

                products_ws: Worksheet = wb.create_sheet("Продукция")

                product_columns_width = [
                    ("A", 15),
                    ("B", 15),
                    ("C", 15),
                    ("D", 50),
                ]
                for col_name, width in product_columns_width:
                    products_ws.column_dimensions[col_name].width = width

                products_ws.append(
                    ["ID", "Уникальный код", "Аггрегировано", "Дата аггрегации"]
                )

                for product in sorted_products:
                    aggregate_value = "Да" if product.is_aggregated else "Нет"

                    products_ws.append(
                        [
                            product.id,
                            product.unique_code,
                            aggregate_value,
                            _excel_dt(product.aggregated_at),
                        ]
                    )

                statistic_ws: Worksheet = wb.create_sheet("Статистика")

                statistic_columns_width = [
                    ("A", 50),
                    ("B", 15),
                ]
                for col_name, width in statistic_columns_width:
                    statistic_ws.column_dimensions[col_name].width = width

                for row in statistic_info:
                    statistic_ws.append(row)
            elif file_format == "pdf":
                TITLE_FONT_SIZE = 14
                TEXT_FONT_SIZE = 12

                col_widths = [15, 50, 40, 70]
                ext = ".pdf"

                pdf = FPDF()
                pdf.add_page()
                pdf.add_font("roboto", fname=str(FONT_PATH))
                pdf.set_font("roboto", size=TITLE_FONT_SIZE)
                pdf.cell(0, 10, "Информация о партии", new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("roboto", size=TEXT_FONT_SIZE)
                for label, value in info_rows:
                    pdf.cell(0, 8, f"{label}: {value}", new_x="LMARGIN", new_y="NEXT")

                pdf.add_page()
                pdf.set_font("roboto", size=TITLE_FONT_SIZE)
                pdf.cell(0, 10, "Продукция", new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("roboto", size=TEXT_FONT_SIZE)

                headers = ["ID", "Уникальный код", "Аггрегирована", "Дата аггрегации"]
                for width, text in zip(col_widths, headers):
                    pdf.cell(width, 8, text, new_x="RIGHT", new_y="TOP")
                pdf.ln(8)
                for product in sorted_products:
                    row = [
                        str(product.id),
                        product.unique_code,
                        "Да" if product.is_aggregated else "Нет",
                        str(product.aggregated_at) if product.aggregated_at else "-",
                    ]
                    for w, text in zip(col_widths, row):
                        pdf.cell(w, 8, text, border=1, new_x="RIGHT", new_y="TOP")
                    pdf.ln(8)

                pdf.add_page()
                pdf.set_font("roboto", size=TITLE_FONT_SIZE)
                pdf.cell(0, 10, "Статистика", new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("roboto", size=TEXT_FONT_SIZE)

                for label, value in statistic_info:
                    pdf.cell(0, 8, f"{label}: {value}", new_x="LMARGIN", new_y="NEXT")

                pdf.add_page()
                pdf.set_font("roboto", size=TITLE_FONT_SIZE)
                pdf.cell(
                    0, 10, "График агрегации по времени", new_x="LMARGIN", new_y="NEXT"
                )
                pdf.set_font("roboto", size=TEXT_FONT_SIZE)

                aggregated_at_points = [
                    product.aggregated_at
                    for product in sorted_products
                    if product.is_aggregated and product.aggregated_at
                ]
                aggregated_at_points.sort()

                if aggregated_at_points:
                    _draw_aggregation_chart(pdf, aggregated_at_points)
                else:
                    pdf.cell(
                        0,
                        8,
                        "Нет аггрегированной продукции для построения графика",
                        new_x="LMARGIN",
                        new_y="NEXT",
                    )

            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as temp:
                tmp_path = temp.name
            try:
                datetime_now = datetime.now(timezone.utc)
                minio_service = get_minio_service()
                if file_format == "excel":
                    wb.save(tmp_path)
                elif file_format == "pdf":
                    pdf.output(tmp_path)
                file_size = os.path.getsize(tmp_path)
                timestamp = datetime_now.strftime("%Y%m%d%H%M%S")
                expires_at = (datetime_now + timedelta(days=EXPIRES_DAYS)).isoformat()

                object_name = f"batch_{batch_id}_report_{timestamp}{ext}"
                file_url = minio_service.upload_file(
                    bucket="reports",
                    file_path=tmp_path,
                    object_name=object_name,
                    expires_days=EXPIRES_DAYS,
                )
            finally:
                os.remove(tmp_path)

        if user_email:
            send_report_email(
                user_email,
                batch_id=batch_id,
                file_name=object_name,
                file_url=file_url,
                expires_at=expires_at,
            )
    except DBAPIError as exc:
        raise self.retry(exc=exc, countdown=2**self.request.retries)

    asyncio.run(
        _emit_report_generated(
            batch_id=batch_id,
            report_type=file_format,
            file_url=file_url,
            expires_at=expires_at,
        )
    )

    return {
        "success": True,
        "file_url": file_url,
        "file_name": object_name,
        "file_size": file_size,
        "expires_at": expires_at,
    }
