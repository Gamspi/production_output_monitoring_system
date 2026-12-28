import asyncio

from fastapi import APIRouter, Response, status

from api.dependencies import DbSessionDep
from api.v1.health_probes import (
    probe_broker,
    probe_minio,
    probe_postgres,
    probe_redis,
)
from api.v1.schemas.health import HealthCheck

router = APIRouter(prefix="/health", tags=["Health"])


@router.get(
    "/",
    response_model=HealthCheck,
    response_model_exclude_none=True,
    summary="Health Check",
    description=(
        "Проверяет зависимости, без которых API не обслуживает трафик: "
        "PostgreSQL, Redis (кэш, rate limit и result backend), MinIO и брокер Celery. "
        "Если хотя бы одна недоступна, status=unhealthy и HTTP 503."
    ),
)
async def health_check(response: Response, db: DbSessionDep):
    postgresql, redis, minio, broker = await asyncio.gather(
        probe_postgres(db),
        probe_redis(),
        probe_minio(),
        probe_broker(),
    )
    checks = {
        "postgresql": postgresql,
        "redis": redis,
        "minio": minio,
        "broker": broker,
    }
    healthy = all(item.status == "up" for item in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthCheck(
        status="healthy" if healthy else "unhealthy",
        checks=checks,
    )
