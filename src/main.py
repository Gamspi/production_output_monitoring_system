import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from api.v1.routers import routes
from core.config import settings
from core.database import dispose_engine
from core.exceptions import register_exception_handlers
from core.logging_config import setup_logging
from core.rate_limit import limiter

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifecycle manager для FastAPI.

    Выполняется при:
    - startup: настройка логирования
    - shutdown: закрытие подключений к БД
    """
    setup_logging()
    logger.info("Application started")

    yield

    await dispose_engine()
    logger.info("Application stopped")


app = FastAPI(
    title=settings.APP_NAME,
    description="REST API Система контроля заданий на выпуск продукции",
    version=settings.VERSION,
    docs_url=settings.DOCS_URL,
    redoc_url=settings.REDOC_URL,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
register_exception_handlers(app)

for route in routes:
    app.include_router(
        route.get('router'),
        prefix=route.get('prefix'),
    )


@app.get("/")
def root():
    """Root endpoint."""
    return {
        "message": "Welcome to Production output task monitoring system",
        "docs": settings.DOCS_URL,
        "version": settings.VERSION,
    }