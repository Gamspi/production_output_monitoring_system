FROM python:3.14-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true

WORKDIR /app

RUN pip install "poetry>=2.0,<3.0"

COPY pyproject.toml poetry.lock ./

RUN poetry install --only main --no-root

FROM python:3.14-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app:/app/src"

WORKDIR /app

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app appuser

COPY --from=builder --chown=appuser:app /app/.venv /app/.venv

COPY --chown=appuser:app src/ ./src/
COPY --chown=appuser:app alembic/ ./alembic/
COPY --chown=appuser:app alembic.ini ./
COPY --chown=appuser:app entrypoint.sh ./

RUN chmod +x entrypoint.sh && chown appuser:app /app

USER appuser

ENTRYPOINT ["./entrypoint.sh"]