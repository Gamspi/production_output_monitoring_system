import logging

from api.v1.schemas.products import ProductCreate, ShowProduct
from core.cache.cache import RedisCache
from core.cache.cache_keys import CachePrefix
from data.repositories.batch_repository import BatchRepository
from data.repositories.product_repository import ProductRepository
from domen.exceptions.batch_exceptions import BatchNotFoundException
from domen.exceptions.product_exceptions import ProductCodeNotUniqueException
from domen.mappers.product_mapper import ProductMapper

logger = logging.getLogger(__name__)


class ProductService:
    def __init__(
        self,
        product_repository: ProductRepository,
        batch_repository: BatchRepository,
        cache: RedisCache,
    ):
        self.product_repository = product_repository
        self.batch_repository = batch_repository
        self.cache = cache

    async def create(self, product_data: ProductCreate) -> ShowProduct:
        current_batch = await self.batch_repository.get_by_id(product_data.batch_id)
        if not current_batch:
            logger.warning(
                "Batch not found for product with batch_id %s", product_data.batch_id
            )
            raise BatchNotFoundException(batch_id=product_data.batch_id)
        is_unique_code = await self.product_repository.check_is_unique_code(
            product_data.unique_code
        )
        if not is_unique_code:
            logger.warning(
                "Product with unique_code %s already exists", product_data.unique_code
            )
            raise ProductCodeNotUniqueException(unique_code=product_data.unique_code)
        result = await self.product_repository.create(
            batch_id=product_data.batch_id,
            unique_code=product_data.unique_code,
        )
        await self.product_repository.commit()

        await self.cache.delete_many(
            self.cache.cache_key(CachePrefix.BATCH_DETAIL, product_data.batch_id),
            self.cache.cache_key(CachePrefix.BATCH_STATISTICS, product_data.batch_id),
            self.cache.cache_key(CachePrefix.DASHBOARD_STATS),
        )

        logger.info("Created product with unique_code %s", product_data.unique_code)

        return ProductMapper.to_show_product(result)
