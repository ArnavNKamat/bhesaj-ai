"""Application configuration.

All secrets and machine-specific settings come from environment variables
(optionally loaded from a local ".env" file). Nothing secret is hardcoded.
"""

import os
import secrets
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def load_env_file(path=BASE_DIR / ".env"):
    """Load KEY=VALUE lines from a .env file into os.environ.

    Real environment variables always win over values in the file.
    This tiny loader avoids adding the python-dotenv dependency.
    """
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file()


def _env_flag(name, default=False):
    """Read a boolean-like environment variable ("1", "true", "yes")."""
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def default_database_path():
    """Return the SQLite file location (kept inside the git-ignored instance/ folder)."""
    configured = os.environ.get("BHESAJ_DATABASE")
    if configured:
        path = Path(configured)
        return path if path.is_absolute() else BASE_DIR / path
    return BASE_DIR / "instance" / "bhesaj.db"


class Config:
    """Default configuration used when running the application."""

    # If SECRET_KEY is not set we generate a temporary one so the app still starts.
    # Sessions then become invalid on every restart; set SECRET_KEY in .env to fix that.
    SECRET_KEY_IS_FROM_ENV = bool(os.environ.get("SECRET_KEY"))
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

    DATABASE = str(default_database_path())

    # Session cookie hardening
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _env_flag("SESSION_COOKIE_SECURE", False)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # Reject unreasonably large request bodies (64 KB is plenty for our forms)
    MAX_CONTENT_LENGTH = 64 * 1024

    # Cross-site request forgery protection for all POST requests
    CSRF_ENABLED = True

    DEBUG = _env_flag("FLASK_DEBUG", False)
    TESTING = False

    # Email / SMTP notification configuration (falls back cleanly to email_outbox audit log)
    ADMIN_CONTACT_EMAIL = os.environ.get("ADMIN_CONTACT_EMAIL", "admin@bhesaj.goa.in")
    SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or 587)
    SMTP_USER = os.environ.get("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_FROM = os.environ.get(
        "SMTP_FROM",
        os.environ.get("ADMIN_CONTACT_EMAIL", "noreply@bhesaj.goa.in"),
    )
    SMTP_USE_TLS = _env_flag("SMTP_USE_TLS", True)

    # Optional Google Places API key for fetching live Google Maps pharmacy storefront photos
    GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY", "").strip()

    # Optional external LLM synthesis providers (falls back cleanly to verified Python Q&A)
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
    BHESAJ_GEMINI_MODEL = os.environ.get("BHESAJ_GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
