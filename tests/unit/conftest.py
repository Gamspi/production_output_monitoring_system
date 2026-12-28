from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.fixture
def cache():
    c = MagicMock()
    c.cache_key = MagicMock(side_effect=lambda prefix, *a, **k: f"{prefix}:{a}")
    for name in ("get", "set", "delete", "delete_many", "delete_pattern"):
        setattr(c, name, AsyncMock(return_value=None))
    return c


@pytest.fixture(autouse=True)
def patched_get_cache(cache):
    """@cached использует get_cache(); подменяем на мок (кэш-промах)."""
    with patch("core.cache.cache.get_cache", return_value=cache):
        yield cache
