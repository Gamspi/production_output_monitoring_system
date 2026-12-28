import pytest

from core.config import settings

pytestmark = pytest.mark.integration

URL = "/api/v1/batches/import"


def _import(client):
    return client.post(URL, files={"file": ("b.xlsx", b"data")})


async def test_import_429_after_limit(client, rate_limit_on):
    limit = int(settings.RATE_LIMIT_IMPORT.split("/")[0])

    for _ in range(limit):
        r = await _import(client)
        assert r.status_code == 202, r.text
        assert "X-RateLimit-Limit" in r.headers

    r = await _import(client)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0


async def test_limit_not_applied_when_disabled(client):
    limit = int(settings.RATE_LIMIT_IMPORT.split("/")[0])

    for _ in range(limit + 2):
        r = await _import(client)
        assert r.status_code == 202, r.text
