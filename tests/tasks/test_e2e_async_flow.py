"""Сценарий из tests/tasks/MANUAL_E2E.md без docker-стенда.

202 → polling → SUCCESS, скачивание файла и webhook с подписью.
Задача выполняется локально (eager), результат лежит в memory-backend.
Перезапуск воркера и beat retry остаются в ручном файле.
"""
import asyncio
import io
import json
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
from openpyxl import load_workbook

from api.dependencies import get_batch_service
from celery.result import AsyncResult
from celery_app import celery_app
from domen.exceptions.batch_exceptions import BatchNotFoundException
from main import app
from tasks.reports import generate_batch_report
from utils.hmac_utils import sign_payload

SECRET = "s3cret"
BATCH_ID = 1


class _Stand(BaseHTTPRequestHandler):
    files: dict[str, bytes] = {}
    hooks: list[tuple[str, str, bytes]] = []

    def do_GET(self):
        body = self.files.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(size)
        signature = self.headers.get("X-Webhook-Signature", "")
        self.hooks.append((self.path, signature, body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, fmt, *args):
        return


def _batch():
    started = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
    naive = started.replace(tzinfo=None)
    products = [
        SimpleNamespace(id=1, unique_code="A", is_aggregated=True, aggregated_at=naive),
    ]
    return SimpleNamespace(
        id=BATCH_ID,
        batch_number=5,
        batch_date=started.date(),
        is_closed=False,
        work_center=SimpleNamespace(name="WC"),
        shift="1",
        team="T",
        nomenclature="N",
        shift_start=started,
        shift_end=started,
        products=products,
    )


def _install_memory_backend():
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    celery_app.conf.task_store_eager_result = True
    celery_app.conf.result_backend = "cache+memory://"
    celery_app._backend_cache = None
    celery_app._local.backend = None
    return celery_app.backend


async def test_report_poll_downloads_file_and_signed_webhook(monkeypatch, celery_eager):
    _Stand.files = {}
    _Stand.hooks = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stand)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base = f"http://{host}:{port}"
    previous_backend_cache = celery_app._backend_cache
    previous_local_backend = getattr(celery_app._local, "backend", None)
    previous_conf = {
        key: celery_app.conf.get(key)
        for key in (
            "task_always_eager",
            "task_eager_propagates",
            "task_store_eager_result",
            "result_backend",
        )
    }
    backend = _install_memory_backend()
    monkeypatch.setattr(generate_batch_report, "store_eager_result", True)
    queued = []
    original_delay = generate_batch_report.delay

    def delay(*args, **kwargs):
        queued.append(args)
        return original_delay(*args, **kwargs)

    monkeypatch.setattr(generate_batch_report, "delay", delay)

    class Service:
        async def ensure_batch_exists(self, batch_id):
            if batch_id != BATCH_ID:
                raise BatchNotFoundException(batch_id=batch_id)

    app.dependency_overrides[get_batch_service] = lambda: Service()

    session = MagicMock()
    session.scalars.return_value.unique.return_value.one_or_none.return_value = _batch()

    @contextmanager
    def report_db():
        yield session

    monkeypatch.setattr("tasks.reports.get_sync_db", report_db)

    def upload(bucket, file_path, object_name, expires_days=7):
        with open(file_path, "rb") as handle:
            _Stand.files[f"/{object_name}"] = handle.read()
        return f"{base}/{object_name}"

    minio = MagicMock()
    minio.upload_file.side_effect = upload
    monkeypatch.setattr("tasks.reports.get_minio_service", lambda: minio)

    subscription = SimpleNamespace(
        id=1,
        url=f"{base}/hook",
        secret_key=SECRET,
        timeout=5,
        retry_count=3,
    )
    delivery_box = {}

    async def active_subscriptions(self, event_type):
        assert event_type == "report_generated"
        return [subscription]

    async def create_delivery(self, **kwargs):
        delivery = SimpleNamespace(
            id=1,
            subscription=subscription,
            attempts=0,
            response_status=None,
            response_body=None,
            delivered_at=None,
            error_message=None,
            **kwargs,
        )
        delivery_box["delivery"] = delivery
        return delivery

    async def commit(self):
        return None

    monkeypatch.setattr(
        "tasks.reports.WebhookSubscriptionRepository.get_active_subscriptions_with_event_type",
        active_subscriptions,
    )
    monkeypatch.setattr(
        "tasks.reports.WebhookDeliveryRepository.create",
        create_delivery,
    )
    monkeypatch.setattr(
        "tasks.reports.WebhookDeliveryRepository.commit",
        commit,
    )

    @asynccontextmanager
    async def resources():
        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        yield SimpleNamespace(session_maker=Session)

    monkeypatch.setattr("tasks.reports.task_resources", resources)

    @contextmanager
    def webhook_db():
        hook_session = MagicMock()
        hook_session.scalars.return_value.one.return_value = delivery_box["delivery"]
        yield hook_session

    monkeypatch.setattr("tasks.webhooks.get_sync_db", webhook_db)

    real_asyncio_run = asyncio.run

    def run_like_worker(coro):
        """Воркер синхронный. В тесте запрос уже внутри event loop, поэтому
        asyncio.run задачи выполняется в отдельном потоке."""
        box: dict = {}

        def target():
            try:
                box["value"] = real_asyncio_run(coro)
            except BaseException as exc:
                box["error"] = exc

        worker = Thread(target=target)
        worker.start()
        worker.join()
        if "error" in box:
            raise box["error"]
        return box.get("value")

    monkeypatch.setattr("tasks.reports.asyncio.run", run_like_worker)

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            missing = await client.post(
                "/api/v1/batches/999/reports",
                json={"format": "excel"},
            )
            assert missing.status_code == 404
            assert missing.json()["detail"] == "Batch with id '999' not found"
            assert queued == []

            unknown = await client.get("/api/v1/tasks/missing-task-id")
            assert unknown.status_code == 200
            assert unknown.json()["status"] == "PENDING"
            assert unknown.json()["result"] is None

            accepted = await client.post(
                f"/api/v1/batches/{BATCH_ID}/reports",
                json={"format": "excel"},
            )
            assert accepted.status_code == 202
            task_id = accepted.json()["task_id"]
            assert task_id
            assert queued == [(BATCH_ID, "excel", None)]

            status = None
            for _ in range(5):
                polled = await client.get(f"/api/v1/tasks/{task_id}")
                status = polled.json()
                if status["status"] == "SUCCESS":
                    break
            assert status["status"] == "SUCCESS"
            assert status["result"]["success"] is True
            file_url = status["result"]["file_url"]

            again = await client.get(f"/api/v1/tasks/{task_id}")
            assert again.json()["status"] == "SUCCESS"
            assert again.json()["result"]["file_url"] == file_url

        downloaded = httpx.get(file_url)
        assert downloaded.status_code == 200
        book = load_workbook(io.BytesIO(downloaded.content))
        info = book["Информация о партии"]
        assert info["A1"].value == "Номер партии"
        assert info["B1"].value == 5

        assert len(_Stand.hooks) == 1
        _path, signature, body = _Stand.hooks[0]
        assert signature == f"sha256={sign_payload(body, SECRET)}"
        payload = json.loads(body)
        assert payload == {
            "batch_id": BATCH_ID,
            "report_type": "excel",
            "file_url": file_url,
            "expires_at": status["result"]["expires_at"],
        }
        assert delivery_box["delivery"].event_type == "report_generated"
        assert delivery_box["delivery"].status == "success"
        stored = AsyncResult(task_id, app=celery_app)
        assert stored.state == "SUCCESS"
        assert backend.get_state(task_id) == "SUCCESS"
    finally:
        server.shutdown()
        thread.join(timeout=3)
        app.dependency_overrides.pop(get_batch_service, None)
        for key, value in previous_conf.items():
            celery_app.conf[key] = value
        celery_app._backend_cache = previous_backend_cache
        celery_app._local.backend = previous_local_backend
