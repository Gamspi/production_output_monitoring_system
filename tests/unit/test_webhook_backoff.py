import pytest

from tasks.webhooks import webhook_retry_countdown


@pytest.mark.parametrize(
    "attempts, expected", [(0, 10), (1, 20), (2, 40), (4, 160)]
)
def test_webhook_retry_countdown(attempts, expected):
    assert webhook_retry_countdown(attempts) == expected
