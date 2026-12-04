"""Application configuration loaded from environment variables and an optional ``.env`` file.

Every variable uses the ``APP_`` prefix (for example ``APP_PORT=8000``). Nothing secret is
hard-coded; see ``.env.example`` in the project root for the full list.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

_DEFAULT_ORIGINS = ",".join(
    [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]
)


class AppConfig(BaseSettings):
    """Infrastructure configuration. Runtime trading settings live in the database instead."""

    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["production", "development", "test"] = "production"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    # Binding to anything but a loopback address exposes the app to the network. It has no user
    # accounts, so this is refused unless explicitly allowed.
    allow_non_loopback: bool = False

    database_path: Path = Path("data/paper_trading.db")
    sample_data_dir: Path = Path("data/sample")
    user_data_dir: Path = Path("data/user")
    backup_dir: Path = Path("data/backups")
    log_dir: Path = Path("logs")
    frontend_dist: Path = Path("frontend/dist")
    pine_dir: Path = Path("pine")

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_retention_rows: int = Field(default=50_000, ge=1_000, le=5_000_000)

    cors_origins: str = _DEFAULT_ORIGINS
    allowed_hosts: str = "localhost,127.0.0.1"
    rate_limit_per_minute: int = Field(default=1200, ge=10, le=100_000)
    rate_limit_write_per_minute: int = Field(default=120, ge=5, le=10_000)

    default_initial_balance: float = Field(default=10_000.0, gt=0, le=1_000_000_000)
    sim_auto_resume: bool = False
    max_upload_mb: int = Field(default=10, ge=1, le=200)

    def path(self, value: Path) -> Path:
        """Resolve a configured path relative to the project root."""
        return value if value.is_absolute() else (PROJECT_ROOT / value).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_host_list(self) -> list[str]:
        hosts = [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]
        if self.env == "test" and "testserver" not in hosts:
            hosts.append("testserver")
        return hosts


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    return AppConfig()
