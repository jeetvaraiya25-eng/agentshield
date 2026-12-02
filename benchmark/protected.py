"""In-process application adapter.

This module does not import the FastAPI application until prepare_application()
confirms that isolation was applied.
"""

from __future__ import annotations

import socket

from benchmark.isolation import IsolationError, IsolationState, configured


_APP = None


def prepare_application(state: IsolationState) -> dict[str, bool]:
    """Load settings, reject a non-isolated configuration, and open the temporary database."""
    if not configured():
        raise IsolationError("isolation_not_applied")
    from app.config import settings

    checks = {
        "database_sqlite": settings.database_url == state.url and settings.database_url.startswith("sqlite"),
        "supabase_blank": settings.supabase_url.strip() == "" and settings.supabase_key.strip() == "",
        "gemini_disabled": settings.gemini_enabled is False,
        "gemini_key_blank": settings.gemini_api_key.strip() == "",
        "pepper_configured": bool(settings.api_key_pepper) and settings.api_key_pepper == state.pepper,
        "network_guard": getattr(socket.getaddrinfo, "_agentshield_benchmark_guard", False) is True
        and getattr(socket.socket.connect, "_agentshield_benchmark_guard", False) is True,
    }
    if not all(checks.values()):
        failed = [name for name, passed in checks.items() if not passed]
        raise IsolationError("isolation_" + "_".join(failed))
    _rebind(state.url)
    import app.database.models  # noqa: F401
    from app.database.connection import Base, engine

    if engine is None:
        raise IsolationError("database_engine_missing")
    Base.metadata.create_all(engine)
    return checks


def prepare_postgres(state: IsolationState) -> dict[str, bool]:
    """Load settings for the explicit local PostgreSQL URL. Do not create or drop tables."""
    if not configured():
        raise IsolationError("isolation_not_applied")
    if state.mode != "postgresql":
        raise IsolationError("postgres_mode_required")
    from app.config import settings

    from benchmark.postgres_url import urls_match

    checks = {
        "database_postgresql": urls_match(settings.database_url, state.url),
        "supabase_blank": settings.supabase_url.strip() == "" and settings.supabase_key.strip() == "",
        "gemini_disabled": settings.gemini_enabled is False,
        "gemini_key_blank": settings.gemini_api_key.strip() == "",
        "pepper_configured": bool(settings.api_key_pepper) and settings.api_key_pepper == state.pepper,
        "network_guard": getattr(socket.getaddrinfo, "_agentshield_benchmark_guard", False) is True
        and getattr(socket.socket.connect, "_agentshield_benchmark_guard", False) is True,
    }
    if not all(checks.values()):
        failed = [name for name, passed in checks.items() if not passed]
        raise IsolationError("isolation_" + "_".join(failed))
    _rebind_postgres(state.url)
    from benchmark.postgres_store import assert_local_and_empty

    assert_local_and_empty()
    checks["identity_confirmed"] = True
    checks["tables_empty_before"] = True
    return checks


def application():
    """Return the FastAPI app after isolation has been prepared."""
    global _APP
    if not configured():
        raise IsolationError("isolation_not_applied")
    if _APP is None:
        from app.main import app

        _APP = app
    return _APP


def reset_database() -> None:
    """Drop and recreate tables so the next scenario starts empty."""
    from app.database.connection import Base, engine

    if engine is None:
        raise IsolationError("database_engine_missing")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


def dispose_database() -> None:
    """Drop tables and close the engine. The caller deletes the temp directory."""
    from app.database.connection import Base, engine

    if engine is None:
        return
    Base.metadata.drop_all(engine)
    engine.dispose()


def _rebind_postgres(url: str) -> None:
    """Replace the import-time engine with a local PostgreSQL engine. The schema is not changed."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import NullPool

    import app.database.connection as connection

    if connection.engine is not None:
        connection.engine.dispose()
    connection.engine = create_engine(url, poolclass=NullPool)
    connection.SessionLocal = sessionmaker(bind=connection.engine, autoflush=False, autocommit=False)


def _rebind(url: str) -> None:
    """Use a SQLite engine that can serve the in-process ASGI client."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import NullPool

    import app.database.connection as connection

    if connection.engine is not None:
        connection.engine.dispose()
    connection.engine = create_engine(url, connect_args={"check_same_thread": False}, poolclass=NullPool)
    connection.SessionLocal = sessionmaker(bind=connection.engine, autoflush=False, autocommit=False)
