import hmac
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from celery.exceptions import Retry

from tasks.webhooks import send_webhook_delivery
from utils.hmac_utils import sign_payload

PAYLOAD = {"b": 2, "a": {"z": 1}}


@pytest.fixture
def delivery():
    sub = SimpleNamespace(
        url="http://hook.local/x", secret_key="s3cret", timeout=5, retry_count=5
    )
    return SimpleNamespace(
        id=1, payload=PAYLOAD, subscription=sub, status="pending",
        attempts=0, response_status=None, response_body=None,
        delivered_at=None, error_message=None,
    )


@pytest.fixture
def setup(patch_db, session, delivery):
    patch_db("tasks.webhooks")
    session.scalars.return_value.one.return_value = delivery
    return session


def _client(post_result=None, post_exc=None):
    cm = MagicMock()
    client = cm.__enter__.return_value
    if post_exc:
        client.post.side_effect = post_exc
    else:
        client.post.return_value = post_result
    return patch("tasks.webhooks.httpx.Client", return_value=cm), client


def _resp(code, text="ok"):
    return SimpleNamespace(status_code=code, text=text)


def test_success(setup, delivery):
    p, client = _client(_resp(200, "x" * 2000))
    with p:
        send_webhook_delivery.delay(1).get()
    assert delivery.status == "success"
    assert delivery.response_status == 200
    assert len(delivery.response_body) == 1000
    assert delivery.delivered_at is not None
    assert delivery.attempts == 0
    setup.commit.assert_called()


def test_hmac_header_and_body(setup, delivery):
    p, client = _client(_resp(204))
    with p:
        send_webhook_delivery.delay(1).get()
    kw = client.post.call_args.kwargs
    assert client.post.call_args.args[0] == delivery.subscription.url
    assert json.loads(kw["content"]) == PAYLOAD
    assert kw["content"] == b'{"a":{"z":1},"b":2}'
    header = kw["headers"]["X-Webhook-Signature"]
    assert header.startswith("sha256=")
    expected = sign_payload(kw["content"], "s3cret")
    assert hmac.compare_digest(header[len("sha256="):], expected)
    assert kw["headers"]["Content-Type"] == "application/json"


def test_non_2xx_retry_countdown_per_attempt(setup, delivery):
    p, _ = _client(_resp(500))
    countdowns = []

    def fake_retry(*a, **kw):
        countdowns.append(kw["countdown"])
        return Retry()

    with p, patch.object(send_webhook_delivery, "retry", side_effect=fake_retry):
        for _ in range(4):
            with pytest.raises(Retry):
                send_webhook_delivery.apply(args=[1], throw=True)
    assert countdowns == [20, 40, 80, 160]
    assert delivery.status == "pending"
    assert delivery.attempts == 4


def test_retry_exhaustion_marks_failed(setup, delivery):
    delivery.attempts = 4
    p, _ = _client(_resp(503))
    with p, patch.object(send_webhook_delivery, "retry") as retry:
        send_webhook_delivery.delay(1).get()
    retry.assert_not_called()
    assert delivery.status == "failed"
    assert delivery.attempts == 5
    assert delivery.error_message == "HTTP 503"


def test_network_error_failed_message(setup, delivery):
    delivery.attempts = 4
    p, _ = _client(post_exc=httpx.ConnectError("boom"))
    with p:
        send_webhook_delivery.delay(1).get()
    assert delivery.status == "failed"
    assert delivery.error_message == "boom"


def test_eager_retry_propagates_with_countdown(setup, delivery):
    p, client = _client(_resp(500))
    with p, pytest.raises(Retry) as ei:
        send_webhook_delivery.delay(1).get()
    assert "20" in str(ei.value)
    assert delivery.attempts == 1 and delivery.status == "pending"


def test_redirect_3xx_is_failure(setup, delivery):
    delivery.attempts = 4
    p, _ = _client(_resp(302))
    with p:
        send_webhook_delivery.delay(1).get()
    assert delivery.status == "failed"
