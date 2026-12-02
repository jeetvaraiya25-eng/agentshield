"""SQLAlchemy engine and request sessions.

Importing this module does not open a connection, and it does not create tables.
If DATABASE_URL is empty, the API can still start. A route that asks for a
session will get a clear error until the variable is set.
"""

from collections.abc import Generator

from fastapi import HTTPException, status
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings
from app.database.diagnostics import category, note, sqlstate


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


def postgres_connect_args() -> dict[str, object]:
    """Timeouts for one PostgreSQL worker. SQLite does not use these values."""
    statement_ms = settings.db_statement_timeout_seconds * 1000
    lock_ms = settings.db_lock_timeout_seconds * 1000
    args: dict[str, object] = {
        "connect_timeout": settings.db_connect_timeout_seconds,
        "options": f"-c statement_timeout={statement_ms} -c lock_timeout={lock_ms}",
    }
    # An explicit driver argument beats PGSSLMODE and a service file. Local
    # development and the benchmark NullPool path do not set this.
    if settings.environment.strip().lower() == "production":
        args["sslmode"] = "verify-full"
    return args


def engine_for_url(url: str) -> Engine:
    """Build an engine without connecting. PostgreSQL gets the configured pool."""
    if url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True)
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        pool_recycle=settings.db_pool_recycle_seconds,
        connect_args=postgres_connect_args(),
    )


def _make_engine() -> Engine | None:
    url = _database_url()
    if url is None:
        return None
    # pool_pre_ping checks a connection only when a session is used, not at import time.
    return engine_for_url(url)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False) if engine is not None else None


def get_db() -> Generator[Session, None, None]:
    """Yield one database session for a FastAPI route, then close it.

    When DATABASE_URL is missing this raises HTTP 503. The API process keeps running.
    """
    if SessionLocal is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured.",
        )
    db = SessionLocal()
    try:
        yield db
    except SQLAlchemyError as exc:
        note(
            "session_error",
            error_class=type(exc).__name__,
            sqlstate=sqlstate(exc),
            category=category(exc),
        )
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
