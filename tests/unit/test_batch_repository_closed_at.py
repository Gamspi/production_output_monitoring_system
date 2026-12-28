"""Правило closed_at живёт в BatchRepository.update_is_closed (сессия замокана)."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.sql.functions import now as sql_now

from data.repositories.batch_repository import BatchRepository

OLD = datetime(2020, 1, 1, tzinfo=timezone.utc)


def repo_with(obj):
    session = MagicMock()
    session.get = AsyncMock(return_value=obj)
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    return BatchRepository(session)


async def test_close_sets_closed_at_now():
    b = SimpleNamespace(is_closed=False, closed_at=None)
    r = await repo_with(b).update_is_closed(1, True)
    assert r.is_closed is True
    assert isinstance(r.closed_at, sql_now)


async def test_reopen_clears_closed_at():
    b = SimpleNamespace(is_closed=True, closed_at=OLD)
    r = await repo_with(b).update_is_closed(1, False)
    assert r.is_closed is False and r.closed_at is None


async def test_not_found_returns_none():
    assert await repo_with(None).update_is_closed(1, True) is None


async def test_reclose_keeps_original_closed_at():
    b = SimpleNamespace(is_closed=True, closed_at=OLD)
    r = await repo_with(b).update_is_closed(1, True)
    assert r.closed_at == OLD


async def test_reopen_open_batch_keeps_none():
    b = SimpleNamespace(is_closed=False, closed_at=None)
    r = await repo_with(b).update_is_closed(1, False)
    assert r.closed_at is None


async def test_team_is_written_when_passed():
    b = SimpleNamespace(is_closed=False, closed_at=None, team="A")
    r = await repo_with(b).update_is_closed(1, False, team="Бригада Петрова")
    assert r.team == "Бригада Петрова"
    assert r.closed_at is None
