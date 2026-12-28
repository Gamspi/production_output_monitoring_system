import uuid

from fastapi import APIRouter, Request, Response, status

from api.dependencies import ProductServiceDep
from api.v1.schemas.errors import error_responses
from api.v1.schemas.products import ProductCreate, ShowProduct
from core.config import settings
from core.rate_limit import limiter

router = APIRouter(prefix="/products", tags=["products"])


@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
    response_model=ShowProduct,
    responses=error_responses(
        {
            404: "Партия не найдена",
            409: "Продукция с таким уникальным кодом уже есть",
        }
    ),
)
@limiter.limit(settings.RATE_LIMIT_PRODUCTS_CREATE)
async def create_product(
    request: Request,
    response: Response,
    product_data: ProductCreate,
    service: ProductServiceDep,
):
    return await service.create(product_data)
