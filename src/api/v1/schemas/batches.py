from datetime import datetime, date

from pydantic import BaseModel, ConfigDict, Field

from api.v1.schemas.products import ShowProduct


class BatchCreate(BaseModel):
    is_closed: bool = Field(..., alias="СтатусЗакрытия")
    task_description: str = Field(..., alias="ПредставлениеЗаданияНаСмену")
    work_center_name: str = Field(..., alias="РабочийЦентр")
    shift: str = Field(..., alias="Смена")
    team: str = Field(..., alias="Бригада")
    batch_number: int = Field(..., alias="НомерПартии")
    batch_date: date = Field(..., alias="ДатаПартии")
    nomenclature: str = Field(..., alias="Номенклатура")
    ekn_code: str = Field(..., alias="КодЕКН")
    work_center_identifier: str = Field(..., alias="ИдентификаторРЦ")
    shift_start: datetime = Field(..., alias="ДатаВремяНачалаСмены")
    shift_end: datetime = Field(..., alias="ДатаВремяОкончанияСмены")
    model_config = ConfigDict(populate_by_name=True)


class BatchUpdate(BaseModel):
    is_closed: bool
    team: str | None = Field(default=None, min_length=1, max_length=255, alias="Бригада")
    model_config = ConfigDict(populate_by_name=True)


class BatchFilterParams(BaseModel):
    is_closed: bool | None = Field(default=None)
    batch_number: int | None = Field(default=None)
    batch_date: date | None = Field(default=None)
    work_center_id: str | None = Field(default=None)
    shift: str | None = Field(default=None)
    limit: int = Field(ge=1, le=100, default=20)
    offset: int = Field(ge=0, default=0)


class ShowBatchWithProducts(BaseModel):
    id: int
    is_closed: bool
    batch_number: int
    batch_date: date
    products: list[ShowProduct]

class ShowBatch(BaseModel):
    id: int
    is_closed: bool
    batch_number: int
    batch_date: date


class BatchAggregate(BaseModel):
    unique_codes: list[str] = Field(..., max_length=100)


class BatchAggregateAsync(BaseModel):
    unique_codes: list[str]
    user_id: int | None = None


class AggregateError(BaseModel):
    code: str
    reason: str


class ShowBatchAggregate(BaseModel):
    success: bool
    failed: int
    total: int
    errors: list[AggregateError]
    aggregated: int
