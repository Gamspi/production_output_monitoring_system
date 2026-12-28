from datetime import datetime

from pydantic import BaseModel, Field

from api.v1.schemas.batches import ShowBatch


class DashboardSummary(BaseModel):
    total_batches: int
    active_batches: int
    closed_batches: int
    total_products: int
    aggregated_products: int
    aggregation_rate: float


class DashboardToday(BaseModel):
    batches_created: int
    batches_closed: int
    products_added: int
    products_aggregated: int


class ShiftStatistics(BaseModel):
    batches: int
    products: int
    aggregated: int


class TopWorkCenter(BaseModel):
    id: str
    name: str
    batches_count: int
    products_count: int
    aggregation_rate: float


class DashboardStatsResponse(BaseModel):
    summary: DashboardSummary
    today: DashboardToday
    by_shift: dict[str, ShiftStatistics]
    top_work_centers: list[TopWorkCenter]
    cached_at: datetime


class BatchProductionStats(BaseModel):
    total_products: int
    aggregated: int
    remaining: int
    aggregation_rate: float


class BatchTimeline(BaseModel):
    shift_duration_hours: float
    elapsed_hours: float
    products_per_hour: float
    estimated_completion: datetime | None


class TeamPerformance(BaseModel):
    team: str
    avg_products_per_hour: float
    efficiency_score: float


class BatchStatisticsResponse(BaseModel):
    batch_info: ShowBatch
    production_stats: BatchProductionStats
    timeline: BatchTimeline
    team_performance: TeamPerformance


class CompareBatchesRequest(BaseModel):
    batch_ids: list[int] = Field(min_length=1, max_length=100)


class BatchComparison(BaseModel):
    batch_id: int
    batch_number: int
    total_products: int
    aggregated: int
    rate: float
    duration_hours: float
    products_per_hour: float


class ComparisonAverage(BaseModel):
    aggregation_rate: float
    products_per_hour: float


class CompareBatchesResponse(BaseModel):
    comparison: list[BatchComparison]
    average: ComparisonAverage
