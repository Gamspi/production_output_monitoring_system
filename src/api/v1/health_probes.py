import asyncio
import logging

import urllib3
from kombu import Connection
from minio import Minio
from redis.asyncio import from_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.schemas.health import DependencyCheck
from core.config import get_celery_settings, get_minio_settings, settings

logger = logging.getLogger(__name__)

PROBE_TIMEOUT_SECONDS = 2.0


def _down(exc: BaseException) -> DependencyCheck:
    return DependencyCheck(status="down", detail=type(exc).__name__)


def _up() -> DependencyCheck:
    return DependencyCheck(status="up")


async def probe_postgres(session: AsyncSession) -> DependencyCheck:
    """SELECT 1 через сессию запроса."""
    try:
        await asyncio.wait_for(
            session.execute(text("SELECT 1")),
            timeout=PROBE_TIMEOUT_SECONDS,
        )
        return _up()
    except Exception as exc:
        logger.warning("health postgresql: %s", type(exc).__name__)
        return _down(exc)


async def _ping_redis(url: str) -> None:
    client = from_url(
        url,
        socket_connect_timeout=PROBE_TIMEOUT_SECONDS,
        socket_timeout=PROBE_TIMEOUT_SECONDS,
    )
    try:
        await asyncio.wait_for(client.ping(), timeout=PROBE_TIMEOUT_SECONDS)
    finally:
        await client.aclose()


async def probe_redis() -> DependencyCheck:
    """Кэш и rate limit (REDIS_URL), плюс result backend, если это Redis."""
    try:
        await _ping_redis(settings.REDIS_URL)
    except Exception as exc:
        logger.warning("health redis cache: %s", type(exc).__name__)
        return DependencyCheck(status="down", detail=f"cache:{type(exc).__name__}")

    try:
        backend = get_celery_settings().CELERY_RESULT_BACKEND
    except Exception as exc:
        logger.warning("health redis result backend: %s", type(exc).__name__)
        return DependencyCheck(
            status="down", detail=f"result_backend:{type(exc).__name__}"
        )
    if backend.startswith(("redis://", "rediss://")) and backend != settings.REDIS_URL:
        try:
            await _ping_redis(backend)
        except Exception as exc:
            logger.warning("health redis result backend: %s", type(exc).__name__)
            return DependencyCheck(
                status="down", detail=f"result_backend:{type(exc).__name__}"
            )
    return _up()


def _minio_list_buckets() -> None:
    cfg = get_minio_settings()
    http = urllib3.PoolManager(
        timeout=urllib3.Timeout(
            connect=PROBE_TIMEOUT_SECONDS, read=PROBE_TIMEOUT_SECONDS
        ),
        retries=False,
    )
    client = Minio(
        endpoint=cfg.MINIO_ENDPOINT,
        access_key=cfg.MINIO_ACCESS_KEY,
        secret_key=cfg.MINIO_SECRET_KEY,
        secure=cfg.MINIO_SECURE,
        http_client=http,
    )
    client.list_buckets()


async def probe_minio() -> DependencyCheck:
    """Доступ и авторизация MinIO (list buckets)."""
    try:
        await asyncio.wait_for(
            asyncio.to_thread(_minio_list_buckets),
            timeout=PROBE_TIMEOUT_SECONDS + 1,
        )
        return _up()
    except Exception as exc:
        logger.warning("health minio: %s", type(exc).__name__)
        return _down(exc)


def _broker_connect() -> None:
    url = get_celery_settings().CELERY_BROKER_URL
    with Connection(url, connect_timeout=PROBE_TIMEOUT_SECONDS) as conn:
        conn.connect()


async def probe_broker() -> DependencyCheck:
    """Соединение с брокером Celery (RabbitMQ)."""
    try:
        await asyncio.wait_for(
            asyncio.to_thread(_broker_connect),
            timeout=PROBE_TIMEOUT_SECONDS + 1,
        )
        return _up()
    except Exception as exc:
        logger.warning("health broker: %s", type(exc).__name__)
        return _down(exc)
