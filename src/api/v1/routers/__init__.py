from api.v1.routers import analytics, batches, products, health, tasks, webhooks
from core.config import settings

routes = (
    {
        "router": batches.router,
        "prefix": settings.API_V1_PREFIX,
    },
    {
        "router": products.router,
        "prefix": settings.API_V1_PREFIX,
    },
    {
        "router": health.router,
        "prefix": settings.API_V1_PREFIX,
    },
    {
        "router": tasks.router,
        "prefix": settings.API_V1_PREFIX,
    },
    {
        "router": webhooks.router,
        "prefix": settings.API_V1_PREFIX,
    },
    {
        "router": analytics.router,
        "prefix": settings.API_V1_PREFIX,
    },
)
