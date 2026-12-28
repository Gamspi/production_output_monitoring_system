from datetime import datetime

from pydantic import BaseModel


class ProductCreate(BaseModel):
    batch_id: int
    unique_code: str


class ShowProduct(BaseModel):
    id: int
    unique_code: str
    is_aggregated: bool
    aggregated_at: datetime | None = None
