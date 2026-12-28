from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest

from storage.minio_service import MinIOService


@pytest.fixture
def svc():
    with patch("storage.minio_service.Minio") as m:
        s = MinIOService()
        s.client = m.return_value
        yield s


def test_upload_returns_presigned_url(svc):
    svc.client.presigned_get_object.return_value = "http://u"
    assert svc.upload_file("exports", "/tmp/a.csv", expires_days=3) == "http://u"
    kw = svc.client.fput_object.call_args.kwargs
    assert kw["bucket_name"] == "exports"
    assert kw["object_name"] == "a.csv"
    assert kw["content_type"] == "text/csv"
    assert svc.client.presigned_get_object.call_args.kwargs["expires"] == timedelta(days=3)


@pytest.mark.parametrize(
    "path,ct",
    [
        ("a.XLSX", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("a.pdf", "application/pdf"),
        ("a.bin", "application/octet-stream"),
        ("noext", "application/octet-stream"),
    ],
)
def test_content_type(svc, path, ct):
    assert svc._get_content_type(path) == ct


def test_upload_error_propagates(svc):
    svc.client.fput_object.side_effect = RuntimeError("down")
    with pytest.raises(RuntimeError):
        svc.upload_file("b", "/tmp/a.csv")
    svc.client.presigned_get_object.assert_not_called()


def test_delete_download_list(svc):
    svc.delete_file("b", "o")
    svc.client.remove_object.assert_called_once_with("b", "o")
    svc.download_file("b", "o", "/tmp/x")
    svc.client.fget_object.assert_called_once()
    svc.list_files("b", prefix="p")
    assert svc.client.list_objects.call_args.kwargs["recursive"] is True
