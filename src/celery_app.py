from celery import Celery
from celery.schedules import crontab

from core.config import get_celery_settings

celery_settings = get_celery_settings()

celery_app = Celery(
    "production_output_monitoring_system",
    broker=celery_settings.CELERY_BROKER_URL,
    backend=celery_settings.CELERY_RESULT_BACKEND,
    broker_connection_retry_on_startup=True,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
)

celery_app.conf.beat_schedule = {
    "auto-close-expired-batches": {
        "task": "tasks.scheduled.auto_close_expired_batches",
        "schedule": crontab(hour=1, minute=0),
    },
    "cleanup-old-files": {
        "task": "tasks.scheduled.cleanup_old_files",
        "schedule": crontab(hour=2, minute=0),
    },
    "update-statistics": {
        "task": "tasks.scheduled.update_cached_statistics",
        "schedule": crontab(minute="*/5"),
    },
    "retry-failed-webhooks": {
        "task": "tasks.scheduled.retry_failed_webhooks",
        "schedule": crontab(minute="*/15"),
    },
}

celery_app.autodiscover_tasks(
    [
        "tasks.aggregation",
        "tasks.reports",
        "tasks.imports",
        "tasks.exports",
        "tasks.scheduled",
        "tasks.webhooks",
    ]
)
