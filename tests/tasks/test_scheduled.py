from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from minio.error import S3Error

from tasks import scheduled


def _obj(name, age_days):
    return SimpleNamespace(
        object_name=name,
        last_modified=datetime.now(timezone.utc) - timedelta(days=age_days),
    )


def test_retry_failed_webhooks_empty(patch_db, session):
    patch_db("tasks.scheduled")
    session.scalars.return_value.all.return_value = []
    with patch.object(scheduled.send_webhook_delivery, "delay") as delay:
        res = scheduled.retry_failed_webhooks.delay().get()
    assert res == {"success": True, "failed": 0, "stuck": 0}
    delay.assert_not_called()


def test_retry_failed_webhooks_resets_and_enqueues_after_commit(patch_db, session):
    patch_db("tasks.scheduled")
    failed = SimpleNamespace(id=1, status="failed", attempts=5, error_message="x")
    stuck = SimpleNamespace(id=2, status="pending", attempts=1, error_message=None)
    session.scalars.return_value.all.return_value = [failed, stuck]
    order = []
    session.commit.side_effect = lambda: order.append("commit")
    with patch.object(
        scheduled.send_webhook_delivery, "delay",
        side_effect=lambda i: order.append(("delay", i)),
    ):
        res = scheduled.retry_failed_webhooks.delay().get()
    assert res == {"success": True, "failed": 1, "stuck": 1}
    assert (failed.status, failed.attempts, failed.error_message) == ("pending", 0, None)
    assert stuck.attempts == 1
    assert order == ["commit", ("delay", 1), ("delay", 2)]


def test_auto_close_no_batches_skips_cache(patch_db, session):
    patch_db("tasks.scheduled")
    session.execute.return_value = []
    with patch.object(scheduled, "_invalidate_closed_batches_cache") as inv:
        res = scheduled.auto_close_expired_batches.delay().get()
    assert res == {"success": True, "closed": 0}
    inv.assert_not_called()
    session.commit.assert_called_once()


def test_auto_close_invalidates_cache(patch_db, session):
    patch_db("tasks.scheduled")
    session.execute.return_value = [(1,), (2,)]
    called = {}

    async def fake(ids):
        called["ids"] = ids

    with patch.object(scheduled, "_invalidate_closed_batches_cache", fake):
        res = scheduled.auto_close_expired_batches.delay().get()
    assert res["closed"] == 2
    assert called["ids"] == [1, 2]


def test_cleanup_old_files_empty(minio):
    minio.list_files.return_value = []
    res = scheduled.cleanup_old_files.delay().get()
    assert res == {"success": True, "deleted": 0, "errors": []}
    minio.delete_file.assert_not_called()


def test_cleanup_deletes_only_old_and_survives_errors(minio):
    objs = {
        "reports": [_obj("old", 40), _obj("new", 1)],
        "exports": [_obj("bad", 99), SimpleNamespace(object_name="nolm", last_modified=None)],
        "imports": [_obj("old2", 31)],
    }
    minio.list_files.side_effect = lambda b: objs[b]

    def delete(bucket, name):
        if name == "bad":
            raise S3Error("c", "m", "r", "id", "h", MagicMock())

    minio.delete_file.side_effect = delete
    res = scheduled.cleanup_old_files.delay().get()
    assert res["deleted"] == 2
    assert len(res["errors"]) == 1
    assert res["errors"][0]["object"] == "bad"
    deleted = [c.args for c in minio.delete_file.call_args_list]
    assert ("reports", "new") not in deleted


def test_update_cached_statistics():
    async def fake():
        return "2026-01-01T00:00:00+00:00"

    with patch.object(scheduled, "_refresh_dashboard_cache", fake):
        res = scheduled.update_cached_statistics.delay().get()
    assert res == {"success": True, "cached_at": "2026-01-01T00:00:00+00:00"}
