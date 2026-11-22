from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Service"
    app_env: str = "development"
    app_version: str = "0.1.0"
    debug: bool = True
    host: str = "0.0.0.0"
    port: int = 8001

    database_url: str = "postgresql+psycopg://aiservice:aiservice@localhost:5432/aiservice"
    redis_url: str = "redis://localhost:6379/0"

    encryption_master_key: str = ""
    admin_api_key: str = ""
    storage_dir: Path = BASE_DIR / "storage"

    # Cấu hình Worker & Redis Queue
    worker_services: str = ""
    worker_concurrency: int = 4
    worker_poll_timeout_seconds: int = 5
    worker_stale_job_timeout_seconds: int = 1800

    # Cấu hình Webhook Dispatcher & Retry Queue
    webhook_concurrency: int = 4
    webhook_timeout_seconds: float = 10.0
    webhook_max_retries: int = 3
    webhook_retry_base_delay_seconds: float = 2.0
    webhook_retry_poll_interval_seconds: float = 1.0

    @property
    def worker_service_list(self) -> list[str]:
        return [item.strip() for item in self.worker_services.split(",") if item.strip()]


settings = Settings()
