from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.v1.schemas.webhooks import (
    WebhookSubscriptionCreate,
    WebhookSubscriptionUpdate,
)
from domen.exceptions.webhook_exceptions import WebhookSubscriptionNotFoundException
from domen.services.webhook_service import WebhookService

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def sub(id=1):
    return SimpleNamespace(id=id, url="http://x", events=["batch_created"],
                           is_active=True, created_at=NOW)


@pytest.fixture
def svc():
    sr, dr = MagicMock(), MagicMock()
    for n in ("create", "get_all", "count", "get_by_id", "update", "delete",
              "commit", "get_active_subscriptions_with_event_type"):
        setattr(sr, n, AsyncMock())
    for n in ("create", "commit", "get_all_for_subscription",
              "count_for_subscription"):
        setattr(dr, n, AsyncMock())
    return WebhookService(sr, dr)


async def test_create_subscription(svc):
    svc.webhook_subscription_repository.create.return_value = sub()
    r = await svc.create_subscription(WebhookSubscriptionCreate(
        url="http://x", events=["batch_created"], secret_key="s"))
    kw = svc.webhook_subscription_repository.create.await_args.kwargs
    assert kw["retry_count"] == 3 and kw["timeout"] == 10
    svc.webhook_subscription_repository.commit.assert_awaited_once()
    assert r.id == 1


async def test_list_empty(svc):
    r = svc.webhook_subscription_repository
    r.get_all.return_value = []
    r.count.return_value = 0
    out = await svc.get_subscriptions_list()
    assert out.items == [] and out.total == 0
    r.get_all.assert_awaited_once_with(limit=100, offset=0)


async def test_deliveries_subscription_not_found(svc):
    svc.webhook_subscription_repository.get_by_id.return_value = None
    with pytest.raises(WebhookSubscriptionNotFoundException) as e:
        await svc.get_subscription_deliveries(5)
    assert e.value.status_code == 404
    svc.webhook_delivery_repository.get_all_for_subscription.assert_not_awaited()


async def test_deliveries_empty(svc):
    svc.webhook_subscription_repository.get_by_id.return_value = sub()
    svc.webhook_delivery_repository.get_all_for_subscription.return_value = []
    svc.webhook_delivery_repository.count_for_subscription.return_value = 0
    out = await svc.get_subscription_deliveries(1, limit=5, offset=2)
    assert out.items == [] and out.total == 0
    svc.webhook_delivery_repository.get_all_for_subscription.assert_awaited_once_with(
        1, limit=5, offset=2)


async def test_update_only_set_fields(svc):
    r = svc.webhook_subscription_repository
    r.update.return_value = sub()
    await svc.update_subscription(1, WebhookSubscriptionUpdate(is_active=False))
    r.update.assert_awaited_once_with(1, is_active=False)
    r.commit.assert_awaited_once()


async def test_update_not_found(svc):
    r = svc.webhook_subscription_repository
    r.update.return_value = None
    with pytest.raises(WebhookSubscriptionNotFoundException):
        await svc.update_subscription(1, WebhookSubscriptionUpdate(timeout=5))
    r.commit.assert_not_awaited()


async def test_delete_ok_and_not_found(svc):
    r = svc.webhook_subscription_repository
    r.delete.return_value = True
    await svc.delete_subscription(1)
    r.commit.assert_awaited_once()
    r.commit.reset_mock()
    r.delete.return_value = False
    with pytest.raises(WebhookSubscriptionNotFoundException):
        await svc.delete_subscription(2)
    r.commit.assert_not_awaited()


async def test_emit_event_no_subscribers(svc):
    svc.webhook_subscription_repository.get_active_subscriptions_with_event_type.return_value = []
    with patch("domen.services.webhook_service.send_webhook_delivery") as task:
        await svc.emit_event("batch_created", {"a": 1})
    svc.webhook_delivery_repository.create.assert_not_awaited()
    task.delay.assert_not_called()


async def test_emit_event_creates_and_dispatches(svc):
    svc.webhook_subscription_repository.get_active_subscriptions_with_event_type.return_value = [
        sub(1), sub(2)]
    svc.webhook_delivery_repository.create.side_effect = [
        SimpleNamespace(id=10), SimpleNamespace(id=11)]
    with patch("domen.services.webhook_service.send_webhook_delivery") as task:
        await svc.emit_event("batch_created", {"a": 1})
    assert svc.webhook_delivery_repository.create.await_count == 2
    kw = svc.webhook_delivery_repository.create.await_args_list[0].kwargs
    assert kw["status"] == "pending" and kw["payload"] == {"a": 1}
    svc.webhook_delivery_repository.commit.assert_awaited_once()
    assert [c.args for c in task.delay.call_args_list] == [(10,), (11,)]
