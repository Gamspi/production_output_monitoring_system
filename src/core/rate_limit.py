from slowapi import Limiter
from slowapi.util import get_remote_address

from core.config import settings

# Лимиты по IP клиента; счётчики хранятся в Redis
limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=settings.REDIS_URL,
    enabled=settings.RATE_LIMIT_ENABLED,
    headers_enabled=True,
)
