"""SQLAlchemy engine and request sessions.

Importing this module does not open a connection, and it does not create tables.
If DATABASE_URL is empty, the API can still start. A route that asks for a
session will get a clear error until the variable is set.
"""

from collections.abc import Generator

from fastapi import HTTPException, status
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Parent class for every table in models.py."""


def _database_url() -> str | None:
    """Return a SQLAlchemy URL, or None when the database is not configured."""
    raw_url = settings.database_url.strip()
    if not raw_url:
        return None
    # Supabase copies a postgresql:// URI. SQLAlchemy needs the psycopg driver name.
    if raw_url.startswith("postgres://"):
        return "postgresql+psycopg://" + raw_url.removeprefix("postgres://")
    if raw_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw_url.removeprefix("postgresql://")
    return raw_url


def _make_engine() -> Engine | None:
    url = _database_url()
    if url is None:
        return None
    # pool_pre_ping checks a connection only when a session is used, not at import time.
    return create_engine(url, pool_pre_ping=True)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False) if engine is not None else None


def get_db() -> Generator[Session, None, None]:
    """Yield one database session for a FastAPI route, then close it.

    When DATABASE_URL is missing this raises HTTP 503. The API process keeps running.
    """
    if SessionLocal is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured. Set DATABASE_URL in backend/.env.",
        )
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
