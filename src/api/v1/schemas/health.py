from typing import Literal

from pydantic import BaseModel


class DependencyCheck(BaseModel):
    """Результат одной проверки зависимости."""

    status: Literal["up", "down"]
    detail: str | None = None


class HealthCheck(BaseModel):
    """Общий статус и результат по каждой зависимости."""

    status: Literal["healthy", "unhealthy"]
    checks: dict[str, DependencyCheck]
