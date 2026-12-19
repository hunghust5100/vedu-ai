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
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8001

    database_url: str = "postgresql+psycopg://aiservice:aiservice@localhost:5432/aiservice"
    redis_url: str = "redis://localhost:6379/0"

    encryption_master_key: str = ""
    admin_api_key: str = ""
    client_api_key: str = ""
    cors_origins: str = ""

    # Giới hạn OCR & cache LlamaCloud (Redis)
    ocr_max_file_bytes: int = 100 * 1024 * 1024
    llamacloud_cache_ttl_seconds: int = 86400

    # Cấu hình S3 / MinIO (lưu ảnh cắt trực tiếp, không lưu ổ cứng local)
    s3_endpoint: str = ""
    s3_region: str = "us-east-1"
    s3_bucket: str = "exam-files"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_path_style_access: bool = True
    s3_auto_create_bucket: bool = False
    s3_ocr_images_prefix: str = "ocr-images"

    # Cấu hình Worker & Redis Queue
    worker_services: str = ""
    worker_concurrency: int = 4
    worker_poll_timeout_seconds: int = 5
    worker_stale_job_timeout_seconds: int = 1800
    worker_stale_recovery_interval_seconds: int = 300

    # Cấu hình Webhook Dispatcher & Retry Queue
    webhook_concurrency: int = 4
    webhook_timeout_seconds: float = 10.0
    webhook_max_retries: int = 3
    webhook_retry_base_delay_seconds: float = 2.0
    webhook_retry_poll_interval_seconds: float = 1.0

    # Cấu hình Transactional Outbox Relay
    outbox_enabled: bool = True
    outbox_poll_interval_seconds: float = 0.5
    outbox_batch_size: int = 20
    outbox_max_retries: int = 5
    outbox_retry_base_delay_seconds: float = 2.0
    outbox_retry_max_delay_seconds: float = 120.0
    outbox_stale_lock_timeout_seconds: int = 300
    outbox_maintenance_interval_seconds: int = 300
    outbox_processed_retention_days: int = 14

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def worker_service_list(self) -> list[str]:
        return [item.strip() for item in self.worker_services.split(",") if item.strip()]


settings = Settings()
