"""SQLAlchemy engine and request sessions.

Importing this module does not open a connection, and it does not create tables.
If DATABASE_URL is empty, the API can still start. A route that asks for a
session will get a clear error until the variable is set.
"""

from collections.abc import Generator

from fastapi import HTTPException, status
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DisconnectionError, SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings
from app.database.diagnostics import category, note, sqlstate
from app.security.production import trusted_root_certificate


class PostgresSessionTimeoutError(RuntimeError):
    """Raised when PostgreSQL session timeouts cannot be set or confirmed."""

    def __init__(self) -> None:
        super().__init__("postgres_session_timeout_rejected")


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
        root = trusted_root_certificate()
        if root is not None:
            args["sslrootcert"] = root
    return args


def _timeout_milliseconds() -> tuple[str, str]:
    """Return validated millisecond values. These are not taken from user text."""
    statement = int(settings.db_statement_timeout_seconds) * 1000
    lock = int(settings.db_lock_timeout_seconds) * 1000
    if statement < 1000 or statement > 60000 or lock < 1000 or lock > 30000:
        raise PostgresSessionTimeoutError
    return str(statement), str(lock)


def _shown_timeout_matches(shown: object, milliseconds: str) -> bool:
    text = str(shown).strip()
    expected = int(milliseconds)
    try:
        if text.endswith("ms"):
            actual = int(float(text[:-2]))
        elif text.endswith("min"):
            actual = int(float(text[:-3]) * 60000)
        elif text.endswith("s"):
            actual = int(float(text[:-1]) * 1000)
        else:
            actual = int(text)
    except ValueError:
        return False
    return actual == expected


def apply_postgres_session_timeouts(connection) -> None:
    """Set session timeouts and confirm them without leaving a transaction open."""
    from psycopg.pq import TransactionStatus

    statement, lock = _timeout_milliseconds()
    previous = connection.autocommit
    try:
        if connection.info.transaction_status != TransactionStatus.IDLE:
            connection.rollback()
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('statement_timeout', %s, false), set_config('lock_timeout', %s, false)",
                (statement, lock),
            )
            cursor.execute("SELECT current_setting('statement_timeout'), current_setting('lock_timeout')")
            shown = cursor.fetchone()
    except PostgresSessionTimeoutError:
        raise
    except Exception:
        raise PostgresSessionTimeoutError from None
    finally:
        connection.autocommit = previous
    if shown is None or not _shown_timeout_matches(shown[0], statement) or not _shown_timeout_matches(shown[1], lock):
        raise PostgresSessionTimeoutError


def _on_postgres_connect(dbapi_connection, _connection_record) -> None:
    apply_postgres_session_timeouts(dbapi_connection)


def _on_postgres_checkout(dbapi_connection, _connection_record, _connection_proxy) -> None:
    try:
        apply_postgres_session_timeouts(dbapi_connection)
    except PostgresSessionTimeoutError:
        raise DisconnectionError("postgres_session_timeout_rejected") from None


def _on_sqlite_connect(dbapi_connection, _connection_record) -> None:
    """Install the policy cap once the policies table exists."""
    from app.security.policy_limit import SQLITE_POLICY_LIMIT_TRIGGER

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'policies'")
        if cursor.fetchone() is None:
            return
        cursor.execute(SQLITE_POLICY_LIMIT_TRIGGER)
    finally:
        cursor.close()


def engine_for_url(url: str) -> Engine:
    """Build an engine without connecting. PostgreSQL gets the configured pool."""
    if url.startswith("sqlite"):
        engine = create_engine(url, pool_pre_ping=True, connect_args={"timeout": 30})
        event.listen(engine, "connect", _on_sqlite_connect)
        return engine
    engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        pool_recycle=settings.db_pool_recycle_seconds,
        connect_args=postgres_connect_args(),
    )
    event.listen(engine, "connect", _on_postgres_connect)
    event.listen(engine, "checkout", _on_postgres_checkout)
    return engine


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
    try:
        db = SessionLocal()
    except SQLAlchemyError as exc:
        note(
            "session_open_error",
            error_class=type(exc).__name__,
            sqlstate=sqlstate(exc),
            category=category(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The database could not complete the request.",
        ) from None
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
