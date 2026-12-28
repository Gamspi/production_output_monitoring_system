import csv
import os
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from tasks.exports import EXPORT_HEADERS, export_batches_to_file


def _batch(n=1):
    now = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
    return SimpleNamespace(
        batch_number=n, batch_date=date(2026, 1, 1), is_closed=False,
        work_center=SimpleNamespace(name="WC", identifier="wc1"),
        shift="1", team="T", nomenclature="N", ekn_code="E",
        task_description="D", shift_start=now, shift_end=now,
    )


@pytest.fixture
def captured(minio):
    box = {}

    def upload(bucket, file_path, object_name, expires_days):
        box.update(bucket=bucket, name=object_name, path=file_path, days=expires_days)
        with open(file_path, "rb") as f:
            box["data"] = f.read()
        return "http://minio/exp"

    minio.upload_file.side_effect = upload
    return box


def test_export_excel(patch_db, session, captured):
    patch_db("tasks.exports")
    session.scalars.return_value.all.return_value = [_batch(1), _batch(2)]
    res = export_batches_to_file.delay({"is_closed": False, "date_from": "2026-01-01"}, "excel").get()
    assert res["success"] and res["total_batches"] == 2
    assert res["file_url"] == "http://minio/exp"
    assert captured["bucket"] == "exports" and captured["name"].endswith(".xlsx")
    assert not os.path.exists(captured["path"])  # tmp удалён
    import io
    ws = load_workbook(io.BytesIO(captured["data"])).active
    assert [c.value for c in ws[1]] == EXPORT_HEADERS
    assert ws.max_row == 3


def test_export_csv_empty(patch_db, session, captured):
    patch_db("tasks.exports")
    session.scalars.return_value.all.return_value = []
    res = export_batches_to_file.delay({}, "csv").get()
    assert res["total_batches"] == 0
    assert captured["name"].endswith(".csv")
    rows = list(csv.reader(captured["data"].decode("utf-8-sig").splitlines()))
    assert rows == [EXPORT_HEADERS]


def test_export_none_filters(patch_db, session, captured):
    patch_db("tasks.exports")
    session.scalars.return_value.all.return_value = []
    assert export_batches_to_file.delay(None).get()["success"]


def test_export_bad_date_filter(patch_db, session, captured):
    patch_db("tasks.exports")
    with pytest.raises(ValueError):
        export_batches_to_file.delay({"date_from": "not-a-date"}).get()


def test_export_upload_failure_removes_tmp(patch_db, session, minio):
    patch_db("tasks.exports")
    session.scalars.return_value.all.return_value = []
    paths = []

    def boom(**kw):
        paths.append(kw["file_path"])
        raise RuntimeError("minio down")

    minio.upload_file.side_effect = boom
    with pytest.raises(RuntimeError):
        export_batches_to_file.delay({}).get()
    assert not os.path.exists(paths[0])


@pytest.mark.integration
@pytest.mark.parametrize("fmt", ["excel", "csv"])
def test_export_real_session_work_center_loaded(fmt, captured, monkeypatch):
    """Батчи читаются реальной сессией; work_center доступен после её закрытия."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from core.config import settings
    from core.database import Base
    import data.models  # noqa: F401
    from data.models import Batch, WorkCenter
    from tasks import exports

    url = (
        f"postgresql+psycopg://{settings.DB_USER}:{settings.DB_PASSWORD}"
        f"@{settings.DB_HOST}:{settings.DB_PORT}/production_control_test"
    )
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)

    with maker() as s:
        wc = WorkCenter(identifier="EXP-WC", name="Export WC")
        s.add(wc)
        s.flush()
        batch = Batch(
            work_center_id=wc.id, batch_number=987654, batch_date=date(2026, 1, 1),
            task_description="D", shift="1", team="T", nomenclature="N",
            ekn_code="E", shift_start=now, shift_end=now,
        )
        s.add(batch)
        s.commit()
        wc_id, batch_id = wc.id, batch.id

    from contextlib import contextmanager

    @contextmanager
    def real_get_sync_db():
        with maker() as s:
            yield s

    monkeypatch.setattr(exports, "get_sync_db", real_get_sync_db)
    try:
        res = export_batches_to_file.delay({"work_center_id": "EXP-WC"}, fmt).get()
        assert res["success"] and res["total_batches"] == 1
    finally:
        with maker() as s:
            s.query(Batch).filter(Batch.id == batch_id).delete()
            s.query(WorkCenter).filter(WorkCenter.id == wc_id).delete()
            s.commit()
        engine.dispose()
