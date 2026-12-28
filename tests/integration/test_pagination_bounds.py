import pytest

pytestmark = pytest.mark.integration

P = "/api/v1"

URLS = [f"{P}/batches/", f"{P}/webhooks/", f"{P}/webhooks/1/deliveries"]


@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": -1}, {"offset": -1}]
)
async def test_invalid_bounds_422(client, url, params):
    r = await client.get(url, params=params)
    assert r.status_code == 422


@pytest.mark.parametrize("url", [f"{P}/batches/", f"{P}/webhooks/"])
async def test_offset_zero_ok(client, url):
    r = await client.get(url, params={"offset": 0})
    assert r.status_code == 200
