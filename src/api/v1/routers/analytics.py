from fastapi import APIRouter

from api.dependencies import AnalyticsServiceDep
from api.v1.schemas.errors import error_responses
from api.v1.schemas.analytics import (
    CompareBatchesRequest,
    CompareBatchesResponse,
    DashboardStatsResponse,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/dashboard", response_model=DashboardStatsResponse)
async def get_dashboard_statistics(service: AnalyticsServiceDep):
    return await service.get_dashboard_statistics()


@router.post(
    "/compare-batches",
    response_model=CompareBatchesResponse,
    responses=error_responses({404: "Одна или несколько партий не найдены"}),
)
async def compare_batches(data: CompareBatchesRequest, service: AnalyticsServiceDep):
    return await service.compare_batches(data.batch_ids)
