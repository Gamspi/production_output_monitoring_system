from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.v1.schemas.products import ProductCreate
from domen.exceptions.batch_exceptions import BatchNotFoundException
from domen.exceptions.product_exceptions import ProductCodeNotUniqueException
from domen.services.product_service import ProductService


@pytest.fixture
def svc(cache):
    pr, br = MagicMock(), MagicMock()
    br.get_by_id = AsyncMock(return_value=SimpleNamespace(id=1))
    pr.check_is_unique_code = AsyncMock(return_value=True)
    pr.create = AsyncMock(return_value=SimpleNamespace(
        id=5, unique_code="u", is_aggregated=False, aggregated_at=None))
    pr.commit = AsyncMock()
    return ProductService(pr, br, cache)


async def test_create_ok(svc, cache):
    r = await svc.create(ProductCreate(batch_id=1, unique_code="u"))
    assert r.id == 5
    svc.product_repository.commit.assert_awaited_once()
    cache.delete_many.assert_awaited_once()
    assert len(cache.delete_many.await_args.args) == 3


async def test_batch_not_found(svc, cache):
    svc.batch_repository.get_by_id.return_value = None
    with pytest.raises(BatchNotFoundException) as e:
        await svc.create(ProductCreate(batch_id=9, unique_code="u"))
    assert e.value.status_code == 404
    svc.product_repository.create.assert_not_awaited()
    cache.delete_many.assert_not_awaited()


async def test_duplicate_code(svc, cache):
    svc.product_repository.check_is_unique_code.return_value = False
    with pytest.raises(ProductCodeNotUniqueException) as e:
        await svc.create(ProductCreate(batch_id=1, unique_code="u"))
    assert e.value.status_code == 409
    svc.product_repository.create.assert_not_awaited()
    svc.product_repository.commit.assert_not_awaited()
