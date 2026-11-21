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


settings = Settings()
