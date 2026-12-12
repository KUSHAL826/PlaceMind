"""Application configuration for PlaceMind."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def _normalize_supabase_url(raw_url: str) -> str:
    """Normalize SUPABASE_URL to its base origin (https://<ref>.supabase.co)."""
    cleaned = str(raw_url or "").strip().strip('"').strip("'")
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return cleaned.rstrip("/")


class ConfigurationError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


def load_environment(env_file: str | Path | None = None) -> None:
    """Load environment variables from .env if present."""
    target = Path(env_file) if env_file else BASE_DIR / ".env"
    if target.exists():
        load_dotenv(dotenv_path=target, override=False)


class Config:
    """Base configuration loaded from environment variables."""

    def __init__(self, overrides: dict | None = None) -> None:
        overrides = overrides or {}

        self.APP_ENV: str = str(
            overrides.get("APP_ENV", os.environ.get("APP_ENV", "development"))
        ).strip().lower()

        self.TESTING: bool = bool(
            overrides.get("TESTING", self.APP_ENV == "testing")
        )
        self.DEBUG: bool = bool(
            overrides.get("DEBUG", self.APP_ENV == "development")
        )

        default_secret = (
            "dev-insecure-placemind-key-change-in-prod"
            if self.APP_ENV != "production"
            else ""
        )
        self.SECRET_KEY: str = str(
            overrides.get("SECRET_KEY")
            or overrides.get("FLASK_SECRET_KEY")
            or os.environ.get("FLASK_SECRET_KEY")
            or default_secret
        )

        self.SESSION_LIFETIME_MINUTES: int = int(
            overrides.get(
                "SESSION_LIFETIME_MINUTES",
                os.environ.get("SESSION_LIFETIME_MINUTES", "480"),
            )
        )
        self.PERMANENT_SESSION_LIFETIME = timedelta(
            minutes=self.SESSION_LIFETIME_MINUTES
        )
        self.SESSION_COOKIE_HTTPONLY: bool = True
        self.SESSION_COOKIE_SAMESITE: str = "Lax"
        self.SESSION_COOKIE_SECURE: bool = bool(
            overrides.get("SESSION_COOKIE_SECURE", self.APP_ENV == "production")
        )
        self.SESSION_COOKIE_NAME: str = "placemind_session"

        self.MAX_CONTENT_LENGTH: int = int(
            overrides.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)
        )

        # Supabase settings (strictly backend-only for service role key)
        self.SUPABASE_URL: str = _normalize_supabase_url(
            str(overrides.get("SUPABASE_URL", os.environ.get("SUPABASE_URL", "")))
        )
        self.SUPABASE_KEY: str = (
            str(overrides.get("SUPABASE_KEY", os.environ.get("SUPABASE_KEY", "")))
            .strip()
            .strip('"')
            .strip("'")
        )
        self.SUPABASE_SERVICE_ROLE_KEY: str = (
            str(
                overrides.get(
                    "SUPABASE_SERVICE_ROLE_KEY",
                    os.environ.get("SUPABASE_SERVICE_ROLE_KEY", ""),
                )
            )
            .strip()
            .strip('"')
            .strip("'")
        )

        requested_backend = str(
            overrides.get("DB_BACKEND", os.environ.get("DB_BACKEND", "auto"))
        ).strip().lower()
        if requested_backend == "auto":
            if self.APP_ENV == "testing":
                self.DB_BACKEND = "sqlite"
            elif self.SUPABASE_URL and self.SUPABASE_SERVICE_ROLE_KEY:
                self.DB_BACKEND = "supabase"
            elif self.APP_ENV == "production":
                self.DB_BACKEND = "supabase"
            else:
                self.DB_BACKEND = "sqlite"
        else:
            self.DB_BACKEND = requested_backend

        default_sqlite = str(BASE_DIR / "local_storage" / "placemind.db")
        self.SQLITE_PATH: str = str(
            overrides.get(
                "SQLITE_PATH", os.environ.get("SQLITE_PATH", default_sqlite)
            )
        )
        self.LOCAL_STORAGE_DIR: str = str(
            overrides.get(
                "LOCAL_STORAGE_DIR",
                os.environ.get(
                    "LOCAL_STORAGE_DIR", str(BASE_DIR / "local_storage" / "buckets")
                ),
            )
        )
        self.FAISS_INDEX_DIR: str = str(
            overrides.get(
                "FAISS_INDEX_DIR",
                os.environ.get(
                    "FAISS_INDEX_DIR", str(BASE_DIR / "local_storage" / "faiss_index")
                ),
            )
        )

        # Password-only admin authentication bootstrap
        self.ADMIN_PASSWORD: str = str(
            overrides.get("ADMIN_PASSWORD", os.environ.get("ADMIN_PASSWORD", ""))
        )

        # Gemini AI settings
        self.GEMINI_API_KEY: str = str(
            overrides.get("GEMINI_API_KEY", os.environ.get("GEMINI_API_KEY", ""))
        ).strip()
        self.GEMINI_MODEL: str = str(
            overrides.get(
                "GEMINI_MODEL", os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
            )
        ).strip() or "gemini-2.5-flash"
        self.GEMINI_EMBEDDING_MODEL: str = str(
            overrides.get(
                "GEMINI_EMBEDDING_MODEL",
                os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
            )
        ).strip() or "gemini-embedding-001"

        self.validate()

    def validate(self) -> None:
        """Validate critical environment requirements."""
        if self.APP_ENV == "production":
            if (
                not self.SECRET_KEY
                or len(self.SECRET_KEY) < 24
                or "change" in self.SECRET_KEY.lower()
                or "insecure" in self.SECRET_KEY.lower()
            ):
                raise ConfigurationError(
                    "FLASK_SECRET_KEY must be a strong secret (>=24 chars) in production."
                )
            if self.DB_BACKEND != "supabase":
                raise ConfigurationError(
                    "Production mode requires DB_BACKEND=supabase."
                )
            if not self.SUPABASE_URL or not self.SUPABASE_SERVICE_ROLE_KEY:
                raise ConfigurationError(
                    "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required in production."
                )
        if self.DB_BACKEND == "supabase":
            if not self.SUPABASE_URL or not self.SUPABASE_SERVICE_ROLE_KEY:
                raise ConfigurationError(
                    "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required when DB_BACKEND=supabase."
                )

    def to_flask_mapping(self) -> dict:
        """Return uppercase attributes expected by Flask app.config."""
        return {k: v for k, v in self.__dict__.items() if k.isupper()}
