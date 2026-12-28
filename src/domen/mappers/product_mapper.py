from api.v1.schemas.products import ShowProduct
from data.models import Product


class ProductMapper:
    @staticmethod
    def to_show_product(product: Product) -> ShowProduct:
        return ShowProduct(
            id=product.id,
            unique_code=product.unique_code,
            is_aggregated=product.is_aggregated,
            aggregated_at=product.aggregated_at,
        )