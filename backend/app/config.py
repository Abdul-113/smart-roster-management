"""Database URL configuration, Neon psycopg3 normalization, and safety guards."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT_DIR / ".env"


def load_root_env() -> None:
    """Load variables from root .env without overriding already-set process env vars."""
    if ENV_FILE.exists():
        load_dotenv(dotenv_path=ENV_FILE, override=False)


def normalize_psycopg_url(raw_url: str, *, require_ssl: bool = True) -> str:
    """Normalize PostgreSQL URL to postgresql+psycopg:// and ensure SSL when required."""
    url = raw_url.strip()
    if not url:
        raise ValueError("Database URL cannot be empty.")

    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    elif url.startswith("postgresql+psycopg2://"):
        url = "postgresql+psycopg://" + url[len("postgresql+psycopg2://") :]
    elif not url.startswith("postgresql+psycopg://"):
        raise ValueError("Database URL must use PostgreSQL (postgresql+psycopg://).")

    parsed = urlparse(url)
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if require_ssl and "sslmode" not in query_params:
        query_params["sslmode"] = "require"

    rebuilt = parsed._replace(query=urlencode(query_params))
    return urlunparse(rebuilt)


def _identity_tuple(url: str) -> tuple[str, int | None, str, str]:
    """Extract normalized (hostname, port, db_path, username) for safe equality checks."""
    parsed = urlparse(normalize_psycopg_url(url, require_ssl=False))
    return (
        (parsed.hostname or "").lower(),
        parsed.port,
        parsed.path.rstrip("/").lower(),
        parsed.username or "",
    )


def database_name_from_url(url: str) -> str:
    """Return the database name component from a PostgreSQL URL."""
    parsed = urlparse(normalize_psycopg_url(url, require_ssl=False))
    return parsed.path.lstrip("/").split("/")[0]


def get_database_url() -> str:
    """Return normalized pooled DATABASE_URL for application runtime."""
    load_root_env()
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        raise RuntimeError("DATABASE_URL is not configured in environment or root .env.")
    return normalize_psycopg_url(raw, require_ssl=True)


def get_direct_url() -> str:
    """Return normalized DIRECT_URL for Alembic migrations, falling back to DATABASE_URL."""
    load_root_env()
    raw = os.getenv("DIRECT_URL", "").strip() or os.getenv("DATABASE_URL", "").strip()
    if not raw:
        raise RuntimeError("Neither DIRECT_URL nor DATABASE_URL is configured.")
    return normalize_psycopg_url(raw, require_ssl=True)


def validate_test_database_url(
    test_url: str | None,
    database_url: str | None = None,
    direct_url: str | None = None,
) -> str:
    """Validate TEST_DATABASE_URL is set, distinct from app DBs, and named with 'test'."""
    __tracebackhide__ = True
    if not test_url or not test_url.strip():
        raise RuntimeError(
            "TEST_DATABASE_URL is not set. Configure a separate Neon branch or database "
            "whose name contains 'test' before running database tests."
        )

    normalized_test = normalize_psycopg_url(test_url, require_ssl=True)
    test_identity = _identity_tuple(normalized_test)

    if database_url and database_url.strip() and _identity_tuple(database_url) == test_identity:
        raise RuntimeError(
            "Refusing to run database tests: TEST_DATABASE_URL matches DATABASE_URL."
        )
    if direct_url and direct_url.strip() and _identity_tuple(direct_url) == test_identity:
        raise RuntimeError(
            "Refusing to run database tests: TEST_DATABASE_URL matches DIRECT_URL."
        )

    db_name = database_name_from_url(normalized_test)
    if "test" not in db_name.lower():
        raise RuntimeError(
            f"Refusing to run database tests: database name {db_name!r} must contain 'test'."
        )

    return normalized_test


def get_test_database_url() -> str:
    """Load and validate TEST_DATABASE_URL for isolated test execution."""
    __tracebackhide__ = True
    load_root_env()
    return validate_test_database_url(
        os.getenv("TEST_DATABASE_URL"),
        os.getenv("DATABASE_URL"),
        os.getenv("DIRECT_URL"),
    )


def validate_reset_target_url(target_url: str, test_url: str | None = None) -> str:
    """Refuse destructive seed --reset against any URL matching the test database rule."""
    normalized = normalize_psycopg_url(target_url, require_ssl=True)
    db_name = database_name_from_url(normalized)
    if "test" in db_name.lower():
        raise RuntimeError(
            f"Refusing --reset against {db_name!r}: target URL matches the test database naming rule."
        )
    if test_url and test_url.strip() and _identity_tuple(test_url) == _identity_tuple(normalized):
        raise RuntimeError(
            "Refusing --reset: target URL matches TEST_DATABASE_URL."
        )
    return normalized
