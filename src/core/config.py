from functools import lru_cache
from typing import Literal
from pydantic import PostgresDsn

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PORT: int
    DEBUG: bool = False
    ENVIRONMENT: Literal["development", "staging", "production"]
    DB_HOST: str
    DB_PORT: int
    DB_USER: str
    DB_PASSWORD: str
    DB_NAME: str
    APP_NAME: str = "Production Output Monitoring System"
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: str = "INFO"
    DATABASE_POOL_SIZE: int = 20
    DOCS_URL: str = "/docs"
    REDOC_URL: str = "/redoc"
    CORS_ORIGINS: list[str] = ["*"]
    VERSION: str = "1.0.0"
    REDIS_URL: str = "redis://localhost:6379/0"
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_BATCHES_CREATE: str = "10/minute"
    RATE_LIMIT_PRODUCTS_CREATE: str = "60/minute"
    RATE_LIMIT_AGGREGATE: str = "30/minute"
    RATE_LIMIT_IMPORT: str = "5/minute"

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def is_dev(self) -> bool:
        return not self.is_production

    @property
    def ASYNC_DATABASE_URL(self) -> str:
        url = PostgresDsn.build(
            scheme="postgresql+asyncpg",
            username=self.DB_USER,
            password=self.DB_PASSWORD,
            host=self.DB_HOST,
            port=self.DB_PORT,
            path=self.DB_NAME,
        )

        return str(url)

    @property
    def SYNC_DATABASE_URL(self) -> str:
        url = PostgresDsn.build(
            scheme="postgresql+psycopg",
            username=self.DB_USER,
            password=self.DB_PASSWORD,
            host=self.DB_HOST,
            port=self.DB_PORT,
            path=self.DB_NAME,
        )

        return str(url)


class MinIOSettings(BaseSettings):
    MINIO_ENDPOINT: str
    MINIO_ACCESS_KEY: str
    MINIO_SECRET_KEY: str
    MINIO_SECURE: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )


class CelerySettings(BaseSettings):
    CELERY_BROKER_URL: str
    CELERY_RESULT_BACKEND: str

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )


class MailSettings(BaseSettings):
    """SMTP для письма со ссылкой на готовый отчёт. Читается только при отправке."""

    SMTP_HOST: str
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str
    SMTP_STARTTLS: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_minio_settings() -> MinIOSettings:
    return MinIOSettings()


@lru_cache(maxsize=1)
def get_celery_settings() -> CelerySettings:
    return CelerySettings()


@lru_cache(maxsize=1)
def get_mail_settings() -> MailSettings:
    return MailSettings()


settings = get_settings()
