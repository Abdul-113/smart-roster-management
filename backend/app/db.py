"""SQLAlchemy engine, session factory, Base class, and connectivity helper."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_database_url


class Base(DeclarativeBase):
    """Declarative base for all relational database models."""


def create_app_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine tuned for Neon pooled/direct psycopg3 connections."""
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_recycle=300,
    )


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return cached runtime SQLAlchemy engine using pooled DATABASE_URL."""
    return create_app_engine(get_database_url())


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    """Return a configured SQLAlchemy sessionmaker."""
    target_engine = engine or get_engine()
    return sessionmaker(bind=target_engine, autocommit=False, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session per request."""
    session_local = get_session_factory()
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def check_db_connectivity(db: Session) -> bool:
    """Execute SELECT 1 against the configured database."""
    result = db.execute(text("SELECT 1")).scalar_one()
    return int(result) == 1
