import io
import os
from unittest.mock import patch

import httpx
import pytest
from openpyxl import Workbook
from sqlalchemy.exc import DBAPIError

from tasks import imports
from tasks.imports import import_batches_from_file


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class R:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


@pytest.fixture
def emit():
    async def fake(**kw):
        fake.calls.append(kw)

    fake.calls = []
    with patch.object(imports, "_emit_import_completed", fake):
        yield fake


def run(content):
    with patch.object(imports.httpx, "get", return_value=R(content)):
        return import_batches_from_file.delay("http://x/f.xlsx", 1).get()


def test_empty_file(emit):
    assert run(_xlsx([])) == {"success": False, "reason": "file is empty"}
    assert emit.calls == []


def test_garbage_file(emit):
    with pytest.raises(Exception):
        run(b"this is not xlsx")


def test_download_http_error_cleans_tmp(emit):
    resp = R(b"")
    def bad():
        raise httpx.HTTPStatusError("404", request=None, response=None)
    resp.raise_for_status = bad
    with patch.object(imports.httpx, "get", return_value=resp):
        with pytest.raises(httpx.HTTPStatusError):
            import_batches_from_file.delay("http://x", 1).get()


def test_only_header_no_rows(emit):
    res = run(_xlsx([["НомерПартии", "ДатаПартии"]]))
    assert res["success"] and res["total"] == 0 and res["imported"] == 0


def test_invalid_rows_reported_not_fatal(emit):
    res = run(_xlsx([["НомерПартии", "ДатаПартии"], ["abc", "bad-date"], [None, None]]))
    assert res["success"] and res["total"] == 1 and res["imported"] == 0
    assert res["errors"][0]["row"] == 2
    assert emit.calls[0]["created"] == 0


def _valid_content():
    from datetime import date, datetime
    headers = ["СтатусЗакрытия", "ПредставлениеЗаданияНаСмену", "РабочийЦентр", "Смена",
               "Бригада", "НомерПартии", "ДатаПартии", "Номенклатура", "КодЕКН",
               "ИдентификаторРЦ", "ДатаВремяНачалаСмены", "ДатаВремяОкончанияСмены"]
    row = [False, "d", "WC", "1", "T", 1, date(2026, 1, 1), "N", "E", "wc1",
           datetime(2026, 1, 1, 8), datetime(2026, 1, 1, 20)]
    return _xlsx([headers, row])


def test_db_error_retry(emit):
    err = DBAPIError("s", {}, Exception("x"))

    async def boom(parsed):
        raise err

    with patch.object(imports, "_import_valid_batches", boom), \
         patch.object(import_batches_from_file, "retry", side_effect=RuntimeError("r")) as r:
        with pytest.raises(RuntimeError):
            run(_valid_content())
    assert r.call_args.kwargs["countdown"] == 1


def test_valid_row_imported(emit):
    async def ok(parsed):
        return [row for row, _ in parsed], []

    with patch.object(imports, "_import_valid_batches", ok):
        res = run(_valid_content())
    assert res["imported"] == 1 and res["failed"] == 0 and res["errors"] == []
    assert emit.calls[0]["created"] == 1


def test_duplicate_rows_in_file(emit):
    c = _valid_content()
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(c))
    ws = wb.active
    ws.append([cell.value for cell in ws[2]])
    buf = io.BytesIO(); wb.save(buf)

    async def ok(parsed):
        return [row for row, _ in parsed], []

    with patch.object(imports, "_import_valid_batches", ok):
        res = run(buf.getvalue())
    assert res["imported"] == 1
    assert {"row": 3, "reason": "duplicate row in file"} in res["errors"]
