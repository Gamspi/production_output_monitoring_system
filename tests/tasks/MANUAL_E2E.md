# Ручная проверка: 202 -> polling -> SUCCESS (docker-compose стенд)

Не автоматизировано: нужны реальные брокер, воркер, MinIO и БД.

1. Поднять стенд и убедиться, что воркер запущен:
   `docker compose up -d --build && docker compose logs -f celery_worker`
2. `BASE=http://localhost` (API проброшен на порт 80 хоста -> `PORT` контейнера; авторизации в API нет).
3. Запустить асинхронную задачу (пример: отчёт по партии), ожидать **202** и `task_id`:
   `curl -i -X POST "$BASE/api/v1/batches/1/reports" -H "Content-Type: application/json" -d '{"format": "excel"}'`
   (аналогично: экспорт партий, импорт файла, массовая агрегация >100 кодов. Точные пути см. в /docs.)
4. Polling статуса, пока не `SUCCESS` (PENDING -> STARTED/PROGRESS -> SUCCESS):
   `curl -s "$BASE/api/v1/tasks/<task_id>"`
   Ожидаем: для PROGRESS есть `current/total/progress`; для SUCCESS в `result` есть
   `file_url` (отчёт/экспорт) либо `imported/failed/errors` (импорт), `aggregated/failed` (агрегация).
5. Скачать файл по `file_url` (presigned MinIO): `curl -o out.xlsx "<file_url>"`, проверить, что файл открывается.
   В `file_url` хост `minio:9000` (резолвится только внутри docker-сети), с хоста:
   `curl --resolve minio:9000:127.0.0.1 -o out.xlsx "<file_url>"`.
6. Негатив: несуществующая партия -> роутер сразу отвечает **404** (`Batch with id 'N' not found`), задача не ставится;
   неверный `task_id` -> `200` со `status: PENDING` (Celery не отличает неизвестный id от ещё не начатой задачи).
7. Webhooks: создать подписку на https://webhook.site, повторить п.3, проверить заголовок
   `X-Webhook-Signature: sha256=<hmac>` и событие (`report_generated`, `import_completed`, ...).
   Остановить приёмник -> убедиться, что доставка уходит в retry (20, 40, 80... c), затем `failed`;
   поднять приёмник и подождать до 15 минут: `retry_failed_webhooks` (beat) должен доставить.
8. Перезапуск воркера во время задачи: `docker compose restart celery_worker` и убедиться, что статус не теряется.
