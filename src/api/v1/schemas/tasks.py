from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field


class TaskAccepted(BaseModel):
    task_id: str
    status: str = "PENDING"
    message: str


class ReportRequest(BaseModel):
    format: Literal["excel", "pdf"] = "excel"
    email: str | None = None


class ExportFilters(BaseModel):
    is_closed: bool | None = None
    date_from: date | None = None
    date_to: date | None = None
    work_center_id: str | None = None
    shift: str | None = None
    batch_number: int | None = None


class ExportRequest(BaseModel):
    format: Literal["excel", "csv"] = "excel"
    filters: ExportFilters = Field(default_factory=ExportFilters)


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    result: Any | None = None
