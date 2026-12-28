# Production Output Monitoring System

Сервис учёта заданий на выпуск продукции в смену: партии, продукция, агрегация, отчёты (Excel/PDF), импорт/экспорт, webhook-уведомления и аналитика.

Стек: Python 3.14, FastAPI, SQLAlchemy 2 (asyncpg / psycopg), Alembic, PostgreSQL 16, Redis 7, MinIO, RabbitMQ, Celery (+ Beat, Flower), Docker Compose.

## Архитектура

```mermaid
flowchart LR
    Client[Клиент] --> API[FastAPI]
    API --> PG[(PostgreSQL)]
    API --> Redis[(Redis)]
    API --> MinIO[(MinIO)]
    API -->|задачи| MQ[[RabbitMQ]]
    Beat[Celery Beat] -->|расписание| MQ
    MQ --> Worker[Celery Worker]
    Worker --> PG
    Worker --> MinIO
    Worker --> Redis
    Worker -->|HTTP POST| Hooks[Получатели webhook]
    Flower[Flower] -.мониторинг.-> MQ
```

Синхронный контур: FastAPI (async SQLAlchemy) обрабатывает запросы, читает и пишет PostgreSQL, использует Redis как кэш. Асинхронный контур: тяжёлые операции (агрегация, отчёты, импорт/экспорт, доставка webhook) уходят через RabbitMQ в Celery worker; результаты задач хранятся в Redis (бэкенд результатов), файлы — в MinIO. Celery Beat по расписанию ставит периодические задачи. Статус задачи доступен через `GET /api/v1/tasks/{task_id}`.

## Быстрый старт

### Требования

- Docker и Docker Compose
- Для шага инициализации MinIO с хоста: Python 3.14 и зависимости проекта (`poetry install`)

### Первый запуск

1. Создать `.env` и заполнить:
   ```bash
   cp .env.example .env
   ```
   При необходимости скорректируйте значения `RABBITMQ_USER`, `RABBITMQ_PASS`, `FLOWER_PORT`, `SMTP_*` и `RATE_LIMIT_*` в `.env`.

2. Поднять сервисы:
   ```bash
   docker compose up -d
   ```
   Для разработки (проброс портов БД и Redis на хост, автоперезагрузка uvicorn, монтирование `src/` и `alembic/` в контейнер API):
   ```bash
   docker compose -f docker-compose.yaml -f compose.dev.yaml up -d
   ```
   Автоперезагрузка включается переменной `UVICORN_RELOAD` (в `.env.example` — `True`).

3. Миграции. Отдельно запускать их не нужно: `entrypoint.sh` контейнера `api` перед стартом uvicorn выполняет `alembic upgrade head`. Вручную (например, после добавления миграции):
   ```bash
   docker compose exec api alembic upgrade head
   ```

4. Настройка MinIO. После первого поднятия окружения нужно один раз создать бакеты в MinIO. Запустить инициализацию бакетов (с хоста, `MINIO_ENDPOINT` временно указывает на `localhost`, так как хостнейм `minio` резолвится только внутри docker-сети; переменная `MINIO_PORT` должна быть доступна в вашей оболочке, иначе подставьте значение из `.env`):
   ```bash
   MINIO_ENDPOINT=localhost:${MINIO_PORT} PYTHONPATH=src python -c "from scripts.init_minio import initialize_minio_buckets; initialize_minio_buckets()"
   ```
   Проверить в консоли MinIO (`http://localhost:9001`, логин/пароль — `MINIO_ROOT_USER`/`MINIO_ROOT_PASSWORD` из `.env`), что появились три пустых бакета: `reports`, `exports`, `imports`.

   Шаг идемпотентен — повторный запуск не упадёт на уже существующих бакетах.

5. Проверка:
   ```bash
   curl http://localhost/api/v1/health/
   ```
   Эндпоинт проверяет PostgreSQL, Redis (кэш/rate limit и result backend), MinIO и брокер RabbitMQ; при недоступности любой зависимости возвращает HTTP `503` и `"status": "unhealthy"`.

## Сервисы и адреса

| Сервис | Адрес / порт | Примечание |
|---|---|---|
| API | `http://localhost` (порт 80 -> `PORT` контейнера) | корень `/` возвращает приветствие и ссылку на docs |
| Swagger UI | `http://localhost/docs` | путь задаётся `DOCS_URL` |
| ReDoc | `http://localhost/redoc` | путь задаётся `REDOC_URL` |
| Flower | `http://localhost:${FLOWER_PORT}` | мониторинг Celery |
| MinIO API | `localhost:${MINIO_PORT}` | S3-совместимое хранилище |
| MinIO Console | `http://localhost:9001` | логин/пароль: `MINIO_ROOT_USER`/`MINIO_ROOT_PASSWORD` |
| RabbitMQ AMQP | `localhost:5672` | брокер Celery |
| RabbitMQ Management | `http://localhost:15672` | логин/пароль: `RABBITMQ_USER`/`RABBITMQ_PASS` |
| PostgreSQL | `localhost:${DB_PORT}` | только с `compose.dev.yaml` |
| Redis | `localhost:${REDIS_PORT}` | только с `compose.dev.yaml` |

Контейнеры `celery_worker` (4 процесса, `--concurrency=4`) и `celery_beat` портов наружу не публикуют.

## Переменные окружения

Читаются из `.env` (Settings в `src/core/config.py`). Внутри docker-сети `docker-compose.yaml` переопределяет часть значений для контейнеров (`DB_HOST=db`, `REDIS_URL`, `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`/`MINIO_SECRET_KEY` из `MINIO_ROOT_*`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`).

| Переменная | Назначение | Обязательна / по умолчанию |
|---|---|---|
| `PORT` | порт uvicorn внутри контейнера | обязательна (в примере `8081`) |
| `ENVIRONMENT` | `development` / `staging` / `production` | обязательна |
| `DEBUG` | режим отладки | `False` |
| `DB_HOST` | хост PostgreSQL | обязательна |
| `DB_PORT` | порт PostgreSQL | обязательна |
| `DB_USER`, `DB_PASSWORD`, `DB_NAME` | доступ к БД | обязательны |
| `APP_NAME` | название приложения (Swagger) | `Production Output Monitoring System` |
| `API_V1_PREFIX` | префикс API | `/api/v1` |
| `LOG_LEVEL` | уровень логирования | `INFO` |
| `DATABASE_POOL_SIZE` | размер пула БД | `20` |
| `DOCS_URL`, `REDOC_URL` | пути Swagger и ReDoc | `/docs`, `/redoc` |
| `CORS_ORIGINS` | разрешённые источники CORS | `["*"]` |
| `VERSION` | версия API | `1.0.0` |
| `REDIS_URL` | подключение к Redis | `redis://localhost:6379/0` |
| `REDIS_PORT` | порт Redis (используется в compose) | в примере `6379` |
| `RATE_LIMIT_ENABLED` | включить rate limiting (slowapi, счётчики в `REDIS_URL`, ключ — IP клиента); при превышении — `429` с `Retry-After` | `True` |
| `RATE_LIMIT_BATCHES_CREATE` | лимит `POST /batches` | `10/minute` |
| `RATE_LIMIT_PRODUCTS_CREATE` | лимит `POST /products` | `60/minute` |
| `RATE_LIMIT_AGGREGATE` | лимит `POST /batches/{id}/aggregate` | `30/minute` |
| `RATE_LIMIT_IMPORT` | лимит `POST /batches/import` | `5/minute` |
| `MINIO_ENDPOINT` | адрес MinIO (`host:port`) | обязательна |
| `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` | ключи доступа MinIO | обязательны |
| `MINIO_SECURE` | использовать HTTPS | `False` |
| `MINIO_PORT` | порт MinIO (используется в compose) | в примере `9000` |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | root-учётные данные контейнера MinIO | нужны compose |
| `CELERY_BROKER_URL` | URL брокера RabbitMQ | обязательна для Celery (в compose задаётся автоматически) |
| `CELERY_RESULT_BACKEND` | бэкенд результатов (Redis) | обязательна для Celery (в compose задаётся автоматически) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM` | письмо со ссылкой на отчёт, если в `POST /batches/{id}/reports` передан `email` | нужны только для отправки; порт по умолчанию `587`, `SMTP_STARTTLS` по умолчанию `True`, `SMTP_USER`/`SMTP_PASSWORD` необязательны |
| `RABBITMQ_USER`, `RABBITMQ_PASS` | учётные данные RabbitMQ | нужны compose (заданы в `.env.example`) |
| `FLOWER_PORT` | порт Flower | нужна compose (задана в `.env.example`) |
| `UVICORN_RELOAD` | автоперезагрузка uvicorn (любое непустое значение включает `--reload`) | необязательна |

## API

Все пути имеют префикс `/api/v1`. Подробные схемы запросов и ответов — в Swagger (`/docs`).

**batches**

| Метод | Путь | Описание |
|---|---|---|
| POST | `/api/v1/batches/` | создать партии (массив) |
| GET | `/api/v1/batches/` | список партий |
| GET | `/api/v1/batches/{batch_id}` | получить партию |
| PATCH | `/api/v1/batches/{batch_id}` | обновить партию |
| GET | `/api/v1/batches/{batch_id}/statistics` | статистика партии |
| POST | `/api/v1/batches/{batch_id}/aggregate` | агрегация продукции партии (синхронно) |
| POST | `/api/v1/batches/{batch_id}/aggregate-async` | агрегация через Celery (202) |
| POST | `/api/v1/batches/{batch_id}/reports` | сформировать отчёт по партии, Excel/PDF (202) |
| POST | `/api/v1/batches/import` | импорт партий из файла (202) |
| POST | `/api/v1/batches/export` | экспорт партий в файл (202) |

**products**

| Метод | Путь | Описание |
|---|---|---|
| POST | `/api/v1/products/` | создать продукцию |

**tasks**

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/v1/tasks/{task_id}` | статус фоновой задачи Celery |

**webhooks**

| Метод | Путь | Описание |
|---|---|---|
| POST | `/api/v1/webhooks/` | создать подписку |
| GET | `/api/v1/webhooks/` | список подписок |
| PATCH | `/api/v1/webhooks/{subscription_id}` | обновить подписку |
| DELETE | `/api/v1/webhooks/{subscription_id}` | удалить подписку |
| GET | `/api/v1/webhooks/{webhook_id}/deliveries` | история доставок |

**analytics**

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/v1/analytics/dashboard` | статистика для дашборда |
| POST | `/api/v1/analytics/compare-batches` | сравнение партий |

**health**

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/v1/health/` | проверка PostgreSQL, Redis, MinIO и брокера (`200` / `503`) |

## Фоновые задачи

Задачи по запросу API:

| Задача | Описание |
|---|---|
| `tasks.aggregation.aggregate_products_batch` | агрегация продукции партии |
| `tasks.reports.generate_batch_report` | отчёт по партии (Excel/PDF), загрузка в MinIO |
| `tasks.imports.import_batches_from_file` | импорт партий из Excel-файла |
| `tasks.exports.export_batches_to_file` | экспорт партий в Excel/CSV по фильтрам |
| `tasks.webhooks.send_webhook_delivery` | отправка webhook с HMAC-подписью, повторы при ошибках |

Расписание Celery Beat:

| Задача | Расписание | Что делает |
|---|---|---|
| `tasks.scheduled.auto_close_expired_batches` | ежедневно в 01:00 | закрывает партии с истёкшей сменой |
| `tasks.scheduled.cleanup_old_files` | ежедневно в 02:00 | удаляет файлы старше 30 дней из бакетов `reports`, `exports`, `imports` |
| `tasks.scheduled.update_cached_statistics` | каждые 5 минут | обновляет кэш статистики дашборда в Redis |
| `tasks.scheduled.retry_failed_webhooks` | каждые 15 минут | повторно ставит в очередь неудачные и зависшие доставки webhook |

## Локальная разработка без Docker

Инфраструктуру (PostgreSQL, Redis, RabbitMQ, MinIO) удобнее поднять через Docker Compose с `compose.dev.yaml`, а API и Celery запускать локально. В `.env` укажите `DB_HOST=localhost`, `REDIS_URL`, `MINIO_ENDPOINT=localhost:<MINIO_PORT>`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` на локальные адреса.

```bash
poetry install
alembic upgrade head        # из корня репозитория
```

Каждый процесс — в отдельном терминале, из каталога `src/`:

```bash
uvicorn main:app --reload --port 8081                    # API
celery -A celery_app worker --loglevel=info --concurrency=4
celery -A celery_app beat --loglevel=info
```

`alembic.ini` добавляет `src` в `sys.path`; в Docker `PYTHONPATH=/app:/app/src`, а Celery запускается как `celery -A src.celery_app ...` из корня.

## Структура проекта

```
src/
├── main.py          # точка входа FastAPI
├── celery_app.py    # конфигурация Celery и расписание Beat
├── api/             # роутеры v1, схемы, зависимости
├── core/            # настройки, БД, кэш, исключения, логирование
├── data/            # модели SQLAlchemy и репозитории
├── domen/           # бизнес-логика: сервисы, мапперы, исключения
├── storage/         # работа с MinIO
├── tasks/           # Celery-задачи
├── utils/           # утилиты (HMAC-подпись webhook)
└── assets/          # шрифты для PDF-отчётов
alembic/             # миграции БД
scripts/             # init_minio.py — создание бакетов
```
