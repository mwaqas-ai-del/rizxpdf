from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RIZXPDF_", env_file=".env", extra="ignore")

    admin_token: str = Field(default="change-this-admin-token")
    key_store: str = Field(default="sqlite")
    database_path: Path = Field(default=Path("./rizxpdf.sqlite3"))
    convex_url: str | None = None
    convex_service_secret: str | None = None
    max_pdf_mb: int = Field(default=50, ge=1, le=500)
    request_timeout_seconds: int = Field(default=30, ge=5, le=300)
    rate_limit_per_minute: int = Field(default=20, ge=1, le=10000)
    max_concurrent_jobs: int = Field(default=2, ge=1, le=64)
    enable_ocr: bool = True
    ocr_engine: str = Field(default="auto")
    ocr_max_workers: int = Field(default=2, ge=1, le=8)
    download_user_agent: str = Field(default="RizXPDF/0.1 (contact: local-development@example.invalid)")
    portal_admin_email: str | None = None
    portal_admin_password: str | None = None
    portal_session_days: int = Field(default=7, ge=1, le=30)
    portal_cookie_secure: bool = False

    @property
    def max_pdf_bytes(self) -> int:
        return self.max_pdf_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
