import io
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from openpyxl import load_workbook
from sqlalchemy.exc import DBAPIError

from domen.mappers.analitics_mapper import AnalyticMapper
from tasks import reports
from tasks.reports import generate_batch_report


def _batch():
    t = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
    naive = t.replace(tzinfo=None)  # колонка DateTime() без tz
    prods = [
        SimpleNamespace(id=2, unique_code="B", is_aggregated=False, aggregated_at=None),
        SimpleNamespace(id=1, unique_code="A", is_aggregated=True, aggregated_at=naive),
    ]
    return SimpleNamespace(
        id=7, batch_number=5, batch_date=t.date(), is_closed=False,
        work_center=SimpleNamespace(name="WC"), shift="1", team="T",
        nomenclature="N", shift_start=t, shift_end=t, products=prods,
    )


@pytest.fixture
def env(patch_db, session, minio):
    patch_db("tasks.reports")
    box = {}

    def upload(bucket, file_path, object_name, expires_days):
        box.update(bucket=bucket, name=object_name, path=file_path)
        with open(file_path, "rb") as f:
            box["data"] = f.read()
        return "http://minio/rep"

    minio.upload_file.side_effect = upload
    emit = AsyncMock()
    with patch.object(reports, "_emit_report_generated", emit):
        box["emit"] = emit
        yield box


def test_report_email_sends_download_link(env, session, monkeypatch):
    session.scalars.return_value.unique.return_value.one_or_none.return_value = _batch()
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_PORT", "2525")
    monkeypatch.setenv("SMTP_FROM", "reports@test")
    monkeypatch.setenv("SMTP_USER", "")
    monkeypatch.setenv("SMTP_PASSWORD", "")
    monkeypatch.setenv("SMTP_STARTTLS", "true")
    from core.config import get_mail_settings

    get_mail_settings.cache_clear()
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["host"] = host
            sent["port"] = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            sent["starttls"] = True

        def login(self, user, password):
            sent["login"] = user

        def send_message(self, message):
            sent["to"] = message["To"]
            sent["subject"] = str(message["Subject"])
            sent["body"] = message.get_content()

    monkeypatch.setattr(reports.smtplib, "SMTP", FakeSMTP)
    try:
        res = generate_batch_report.delay(7, "excel", "user@example.com").get()
    finally:
        get_mail_settings.cache_clear()

    assert res["success"]
    assert sent["host"] == "smtp.test"
    assert sent["port"] == 2525
    assert sent["starttls"] is True
    assert "login" not in sent
    assert sent["to"] == "user@example.com"
    assert sent["subject"] == "Отчёт по партии 7"
    assert res["file_url"] in sent["body"]
    assert res["file_name"] in sent["body"]
    assert res["expires_at"] in sent["body"]


def test_report_without_email_does_not_open_smtp(env, session, monkeypatch):
    session.scalars.return_value.unique.return_value.one_or_none.return_value = _batch()

    def boom(*args, **kwargs):
        raise AssertionError("smtp should not open")

    monkeypatch.setattr(reports.smtplib, "SMTP", boom)
    res = generate_batch_report.delay(7, "excel").get()
    assert res["success"]


def test_excel_report(env, session):
    session.scalars.return_value.unique.return_value.one_or_none.return_value = _batch()
    res = generate_batch_report.delay(7, "excel").get()
    assert res["success"] and res["file_url"] == "http://minio/rep"
    assert res["file_size"] == len(env["data"]) > 0
    assert env["bucket"] == "reports" and env["name"].startswith("batch_7_report_")
    assert not os.path.exists(env["path"])
    wb = load_workbook(io.BytesIO(env["data"]))
    assert wb.sheetnames == ["Информация о партии", "Продукция", "Статистика"]
    assert wb["Продукция"].max_row == 3
    env["emit"].assert_awaited_once()


def _speed(ws):
    return next(
        ws.cell(row, 2).value
        for row in range(1, ws.max_row + 1)
        if ws.cell(row, 1).value == "Средняя скорость"
    )


def test_excel_average_speed_matches_batch_statistics(env, session, monkeypatch):
    start = datetime(2026, 1, 30, 8, tzinfo=timezone.utc)
    now = start + timedelta(hours=8)
    batch = _batch()
    batch.shift_start = start
    batch.shift_end = start + timedelta(hours=12)
    batch.products = [
        SimpleNamespace(id=i, unique_code=str(i), is_aggregated=True, aggregated_at=now)
        for i in range(850)
    ]
    session.scalars.return_value.unique.return_value.one_or_none.return_value = batch

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(reports, "datetime", Frozen)
    generate_batch_report.delay(7, "excel").get()
    ws = load_workbook(io.BytesIO(env["data"]))["Статистика"]
    expected = AnalyticMapper.to_batch_statistics(
        batch, total_products=850, aggregated=850, now=now
    ).timeline.products_per_hour
    assert expected == 106.25
    assert _speed(ws) == expected


def test_excel_average_speed_is_zero_before_one_minute(env, session, monkeypatch):
    start = datetime(2026, 1, 30, 8, tzinfo=timezone.utc)
    now = start + timedelta(seconds=30)
    batch = _batch()
    batch.shift_start = start
    batch.shift_end = start + timedelta(hours=12)
    session.scalars.return_value.unique.return_value.one_or_none.return_value = batch

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(reports, "datetime", Frozen)
    generate_batch_report.delay(7, "excel").get()
    ws = load_workbook(io.BytesIO(env["data"]))["Статистика"]
    assert _speed(ws) == 0.0


def test_excel_report_tz_aware_aggregated_at(env, session):
    batch = _batch()
    aware = datetime(2026, 1, 1, 9, 30, tzinfo=timezone.utc)
    batch.products[1].aggregated_at = aware
    session.scalars.return_value.unique.return_value.one_or_none.return_value = batch
    res = generate_batch_report.delay(7, "excel").get()
    assert res["success"]
    ws = load_workbook(io.BytesIO(env["data"]))["Продукция"]
    assert ws.cell(2, 4).value == aware.replace(tzinfo=None)
    assert ws.cell(3, 4).value == "-"


def test_pdf_report(env, session):
    session.scalars.return_value.unique.return_value.one_or_none.return_value = _batch()
    res = generate_batch_report.delay(7, "pdf").get()
    assert env["data"].startswith(b"%PDF")
    assert res["file_name"].endswith(".pdf")


def test_font_path_exists():
    assert reports.FONT_PATH.is_absolute()
    assert reports.FONT_PATH.exists()


def test_pdf_report_independent_of_cwd(env, session, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    session.scalars.return_value.unique.return_value.one_or_none.return_value = _batch()
    generate_batch_report.delay(7, "pdf").get()
    assert env["data"].startswith(b"%PDF")


def test_batch_not_found(env, session, minio):
    session.scalars.return_value.unique.return_value.one_or_none.return_value = None
    res = generate_batch_report.delay(99).get()
    assert res == {"success": False, "reason": "batch 99 not found"}
    minio.upload_file.assert_not_called()
    env["emit"].assert_not_awaited()


def test_db_error_triggers_retry_with_backoff(env, session):
    err = DBAPIError("s", {}, Exception("x"))
    session.scalars.side_effect = err
    with patch.object(generate_batch_report, "retry", side_effect=RuntimeError("retried")) as r:
        with pytest.raises(RuntimeError, match="retried"):
            generate_batch_report.delay(7).get()
    assert r.call_args.kwargs["countdown"] == 1
    assert r.call_args.kwargs["exc"] is err


def test_upload_failure_cleans_tmp(env, session, minio):
    session.scalars.return_value.unique.return_value.one_or_none.return_value = _batch()
    paths = []

    def boom(**kw):
        paths.append(kw["file_path"])
        raise RuntimeError("down")

    minio.upload_file.side_effect = boom
    with pytest.raises(RuntimeError):
        generate_batch_report.delay(7).get()
    assert not os.path.exists(paths[0])
