from contextlib import contextmanager
from unittest.mock import MagicMock

import pytest

from celery_app import celery_app


@pytest.fixture(autouse=True)
def celery_eager():
    keys = ("task_always_eager", "task_eager_propagates")
    old = {k: celery_app.conf.get(k) for k in keys}
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    yield celery_app
    for k, v in old.items():
        celery_app.conf[k] = v


@pytest.fixture
def session():
    return MagicMock(name="session")


@pytest.fixture
def patch_db(session, monkeypatch):
    """Подменяет get_sync_db в указанных модулях задач на фейковый контекст."""

    @contextmanager
    def fake_get_sync_db():
        yield session

    def apply(*module_names):
        import importlib

        for name in module_names:
            mod = importlib.import_module(name)
            monkeypatch.setattr(mod, "get_sync_db", fake_get_sync_db)
        return session

    return apply


@pytest.fixture
def minio(monkeypatch):
    svc = MagicMock(name="minio_service")
    svc.upload_file.return_value = "http://minio/presigned"
    import importlib

    for name in ("tasks.exports", "tasks.reports", "tasks.scheduled"):
        monkeypatch.setattr(importlib.import_module(name), "get_minio_service", lambda: svc)
    return svc
