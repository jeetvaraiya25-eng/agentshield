"""Database isolation and temporary database cleanup."""

import hashlib
import socket
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, text

from benchmark.isolation import GuardError, IsolationError, connection_allowed, current, discard


def test_loaded_settings_use_the_temporary_sqlite_database() -> None:
    from app.config import settings

    state = current()
    assert settings.database_url.startswith("sqlite")
    assert settings.database_url == state.url
    assert "postgres" not in settings.database_url.lower()
    assert settings.supabase_url == ""
    assert settings.supabase_key == ""
    assert settings.gemini_enabled is False
    assert settings.gemini_api_key == ""
    pepper_hash = hashlib.sha256(settings.api_key_pepper.encode()).hexdigest()
    assert pepper_hash == hashlib.sha256(state.pepper.encode()).hexdigest()
    assert settings.api_key_pepper != ""


def test_network_guard_blocks_non_local_names_and_allows_loopback() -> None:
    socket.getaddrinfo("127.0.0.1", 9)
    before = current().blocked
    with_raises = False
    try:
        socket.getaddrinfo("example.com", 80)
    except OSError as exc:
        with_raises = True
        assert "example.com" not in str(exc)
    assert with_raises
    assert current().blocked == before + 1


def test_direct_ip_connections_are_blocked_without_echoing_the_address() -> None:
    state = current()
    before = state.blocked_connections
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with_raises = False
        try:
            sock.connect(("8.8.8.8", 53))
        except GuardError as exc:
            with_raises = True
            assert "8.8.8.8" not in str(exc)
        assert with_raises
        assert connection_allowed(("127.0.0.1", 9)) is False
        assert state.blocked_connections == before + 1
        allowed = set(state.allowed_connect)
        state.allowed_connect.add(("127.0.0.1", 5433))
        assert connection_allowed(("127.0.0.1", 5433)) is True
        assert connection_allowed(("8.8.8.8", 443)) is False
        state.allowed_connect.clear()
        state.allowed_connect.update(allowed)
    finally:
        sock.close()


def test_temporary_database_directory_is_removed() -> None:
    directory = Path(tempfile.mkdtemp(prefix="agentshield-benchmark-test-"))
    database = directory / "example.db"
    engine = create_engine("sqlite+pysqlite:///" + database.resolve().as_posix())
    with engine.connect() as connection:
        connection.execute(text("create table example (id integer)"))
        connection.commit()
    engine.dispose()
    assert database.exists()
    assert discard(directory) is True
    assert not directory.exists()
    assert not database.exists()


def test_discard_reports_failure_without_hiding_it(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    try:
        discard(missing)
    except FileNotFoundError:
        return
    raise AssertionError("discard must not claim a missing directory was removed")


def test_isolation_error_does_not_include_a_database_url() -> None:
    error = IsolationError("database_url_mismatch")
    assert "sqlite" not in str(error)
    assert "postgres" not in str(error)
