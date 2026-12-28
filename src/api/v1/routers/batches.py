import os
import tempfile
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from api.dependencies import AnalyticsServiceDep, BatchServiceDep
from api.v1.schemas.analytics import BatchStatisticsResponse
from api.v1.schemas.batches import (
    BatchCreate,
    BatchUpdate,
    BatchFilterParams,
    BatchAggregate,
    BatchAggregateAsync,
    ShowBatchWithProducts,
    ShowBatch,
    ShowBatchAggregate,
)
from api.v1.schemas.errors import error_responses
from api.v1.schemas.tasks import ExportRequest, ReportRequest, TaskAccepted
from core.config import settings
from core.rate_limit import limiter
from storage.minio_service import get_minio_service
from tasks.aggregation import aggregate_products_batch
from tasks.exports import export_batches_to_file
from tasks.imports import import_batches_from_file
from tasks.reports import generate_batch_report

router = APIRouter(prefix="/batches", tags=["batches"])


@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
    response_model=list[ShowBatch],
    responses=error_responses(
        {409: "Партия с таким номером и датой уже есть"}
    ),
)
@limiter.limit(settings.RATE_LIMIT_BATCHES_CREATE)
async def create_batch(
    request: Request,
    response: Response,
    butch_list_data: list[BatchCreate],
    service: BatchServiceDep,
):
    return await service.create_batches(butch_list_data)


@router.get(
    "/{batch_id}",
    response_model=ShowBatchWithProducts,
    responses=error_responses({404: "Партия не найдена"}),
)
async def get_batch(batch_id: int, service: BatchServiceDep):
    return await service.get_batch_with_products(batch_id)


@router.get(
    "/{batch_id}/statistics",
    response_model=BatchStatisticsResponse,
    responses=error_responses({404: "Партия не найдена"}),
)
async def get_batch_statistics(batch_id: int, service: AnalyticsServiceDep):
    return await service.get_batch_statistics(batch_id)


@router.get(
    "/",
    response_model=list[ShowBatch],
)
async def get_all_batches(
    service: BatchServiceDep, params: Annotated[BatchFilterParams, Query()]
):
    return await service.get_batches_list(params)


@router.patch(
    "/{batch_id}",
    response_model=ShowBatch,
    responses=error_responses({404: "Партия не найдена"}),
)
async def update_batch(
    batch_id: int,
    batch_update_data: BatchUpdate,
    service: BatchServiceDep,
):
    return await service.update_batch(batch_id, batch_update_data)


@router.post(
    "/{batch_id}/aggregate",
    response_model=ShowBatchAggregate,
    responses=error_responses({404: "Партия не найдена"}),
)
@limiter.limit(settings.RATE_LIMIT_AGGREGATE)
async def product_aggregate(
    request: Request,
    response: Response,
    batch_id: int,
    aggregate_data: BatchAggregate,
    service: BatchServiceDep,
):
    return await service.batch_aggregate(
        batch_id=batch_id, aggregate_data=aggregate_data
    )


@router.post(
    "/{batch_id}/aggregate-async",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskAccepted,
    responses={
        202: {
            "model": TaskAccepted,
            "description": "Задача агрегации поставлена в очередь",
        },
        **error_responses({404: "Партия не найдена"}),
    },
)
async def aggregate_batch_async(
    batch_id: int, aggregate_data: BatchAggregateAsync, service: BatchServiceDep
):
    await service.ensure_batch_exists(batch_id)
    task = aggregate_products_batch.delay(
        batch_id, aggregate_data.unique_codes, aggregate_data.user_id
    )
    return TaskAccepted(task_id=task.id, message="Aggregation task started")


@router.post(
    "/{batch_id}/reports",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskAccepted,
    responses={
        202: {
            "model": TaskAccepted,
            "description": "Задача отчёта поставлена в очередь",
        },
        **error_responses({404: "Партия не найдена"}),
    },
)
async def create_batch_report(
    batch_id: int, report_data: ReportRequest, service: BatchServiceDep
):
    await service.ensure_batch_exists(batch_id)
    task = generate_batch_report.delay(
        batch_id, report_data.format, report_data.email
    )
    return TaskAccepted(task_id=task.id, message="Report generation task started")


@router.post(
    "/import",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskAccepted,
    responses={
        202: {
            "model": TaskAccepted,
            "description": "Задача импорта поставлена в очередь",
        },
    },
)
@limiter.limit(settings.RATE_LIMIT_IMPORT)
async def import_batches(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    user_id: int | None = Form(None),
):
    suffix = os.path.splitext(file.filename or "")[1] or ".xlsx"
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    object_name = f"{timestamp}_{file.filename}" if file.filename else f"{timestamp}{suffix}"

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp:
        tmp_path = temp.name
        temp.write(await file.read())

    try:
        minio_service = get_minio_service()
        file_url = await run_in_threadpool(
            minio_service.upload_file,
            bucket="imports",
            file_path=tmp_path,
            object_name=object_name,
        )
    finally:
        os.remove(tmp_path)

    task = import_batches_from_file.delay(file_url, user_id)
    return TaskAccepted(task_id=task.id, message="Import task started")


@router.post(
    "/export",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskAccepted,
    responses={
        202: {
            "model": TaskAccepted,
            "description": "Задача экспорта поставлена в очередь",
        },
    },
)
async def export_batches(export_data: ExportRequest):
    task = export_batches_to_file.delay(
        export_data.filters.model_dump(mode="json"), export_data.format
    )
    return TaskAccepted(task_id=task.id, message="Export task started")
