from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Notification Service"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://notification:notification@localhost:5432/notification"
    redis_url: str = "redis://localhost:6379/0"
    rate_limit_per_hour: int = 100
    outbox_batch_size: int = 100
    provider_failure_rate: float = 0.0

    model_config = SettingsConfigDict(env_file=".env", env_prefix="NOTIFICATION_", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
