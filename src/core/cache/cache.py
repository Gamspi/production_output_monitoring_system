import hashlib
import json
from functools import wraps, lru_cache
from typing import Any

import redis.asyncio as aioredis
from redis.exceptions import RedisError
import logging
import inspect

from core.config import settings

logger = logging.getLogger("cache.redis")


class RedisCache:
    def __init__(self, url):
        self._redis = aioredis.from_url(url)

    async def get[T](self, key: str) -> T | None:
        try:
            raw = await self._redis.get(key)
            if raw is None:
                return None
            logger.info(f"get %s from redis cache", key)
            return json.loads(raw)
        except (RedisError, json.JSONDecodeError) as exc:
            logger.warning("cache get failed for %s: %s", key, exc)
            return None

    async def set[T](self, key: str, value: T, ttl: int) -> None:
        try:
            if isinstance(value, list):
                payload = [
                    v.model_dump(mode="json") if hasattr(v, "model_dump") else v
                    for v in value
                ]
            else:
                payload = (
                    value.model_dump(mode="json")
                    if hasattr(value, "model_dump")
                    else value
                )
            await self._redis.setex(key, ttl, json.dumps(payload, default=str))
        except (RedisError, TypeError) as exc:
            logger.warning("cache set failed for %s: %s", key, exc)

    async def delete(self, key: str) -> None:
        try:
            await self._redis.delete(key)
        except RedisError as exc:
            logger.warning("cache delete failed for %s: %s", key, exc)

    async def close(self) -> None:
        try:
            await self._redis.aclose()
        except RedisError as exc:
            logger.warning("cache close failed: %s", exc)

    async def delete_pattern(self, pattern: str) -> None:
        try:
            keys = [key async for key in self._redis.scan_iter(pattern)]
            if keys:
                await self._redis.delete(*keys)
        except RedisError as exc:
            logger.warning("cache clear_prefix failed for %s: %s", pattern, exc)

    async def delete_many(self, *keys: str) -> None:
        try:
            if keys:
                await self._redis.delete(*keys)
        except RedisError as exc:
            logger.warning("cache delete_many failed for %s: %s", keys, exc)

    @staticmethod
    def cache_key(prefix: str, *args, **kwargs: Any) -> str:
        payload = json.dumps(
            {"args": args, "kwargs": kwargs}, sort_keys=True, default=str
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return f"{prefix}:{digest}"


@lru_cache(maxsize=1)
def get_cache() -> RedisCache:
    return RedisCache(settings.REDIS_URL)


def cached(ttl: int, key_prefix: str):
    def decorator(func):
        params = list(inspect.signature(func).parameters)
        skip_first = bool(params) and params[0] in ("self", "cls")
        @wraps(func)
        async def wrapper(*args, **kwargs) -> Any:
            cache = get_cache()
            key_args = args[1:] if skip_first else args
            key = cache.cache_key(key_prefix, *key_args, **kwargs)
            cached_value = await cache.get(key)
            if cached_value is not None:
                return cached_value
            result = await func(*args, **kwargs)
            await cache.set(key, result, ttl)

            return result

        return wrapper

    return decorator
