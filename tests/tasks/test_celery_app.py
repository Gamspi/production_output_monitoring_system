from celery_app import celery_app


def test_serializers():
    assert celery_app.conf.task_serializer == "json"
    assert celery_app.conf.accept_content == ["json"]


def test_beat_schedule_tasks_registered():
    import tasks.aggregation, tasks.exports, tasks.imports  # noqa: F401
    import tasks.reports, tasks.scheduled, tasks.webhooks  # noqa: F401

    for entry in celery_app.conf.beat_schedule.values():
        assert entry["task"] in celery_app.tasks


def test_all_tasks_registered():
    import tasks.aggregation, tasks.exports, tasks.imports  # noqa: F401
    import tasks.reports, tasks.scheduled, tasks.webhooks  # noqa: F401

    for name in (
        "tasks.aggregation.aggregate_products_batch",
        "tasks.imports.import_batches_from_file",
        "tasks.exports.export_batches_to_file",
        "tasks.reports.generate_batch_report",
        "tasks.webhooks.send_webhook_delivery",
    ):
        assert name in celery_app.tasks
