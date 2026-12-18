"""Set a safe test environment before the application is imported.

Python socket wrappers do not cover libpq. They are not an operating-system firewall.
A PostgreSQL test can still open a native connection, so that mode accepts only the
local test database URL before the application starts.
"""

from __future__ import annotations

import atexit
import os
import shutil
import socket
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse

PEPPER = "test-pepper-not-a-secret"
_POSTGRES_FILES = {
    "test_postgres_integration.py",
    "test_postgres_session_timeouts.py",
    "test_policy_migration.py",
    "test_sdk_postgres.py",
}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_APPLIED = False
_ALLOW_POSTGRES = False
_LOCK = threading.Lock()
_SQLITE_DIR: Path | None = None
_ORIGINAL_SOCKETS: dict | None = None


class IsolationError(RuntimeError):
    """Raised when test isolation cannot be established. The message is a code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class GuardError(OSError):
    """Raised when a test tries to resolve or connect to a destination that is not allowed."""

    def __init__(self) -> None:
        super().__init__("test isolation blocked a non-local network operation")


def install(args: list[str] | None = None) -> str:
    """Apply SQLite isolation, or validated local PostgreSQL for a dedicated test process."""
    global _APPLIED, _ALLOW_POSTGRES
    if "app.config" in sys.modules or "app.database.connection" in sys.modules or "app.main" in sys.modules:
        raise IsolationError("settings_initialized_before_isolation")
    if _APPLIED:
        return "postgresql" if _ALLOW_POSTGRES else "sqlite"
    mode = "postgresql" if _explicit_postgres(sys.argv[1:] if args is None else args) else "sqlite"
    _set_common()
    if mode == "postgresql":
        os.environ["DATABASE_URL"] = _postgres_url(os.environ.get("TEST_DATABASE_URL", ""))
        _ALLOW_POSTGRES = True
    else:
        os.environ.pop("TEST_DATABASE_URL", None)
        os.environ["DATABASE_URL"] = _sqlite_url()
        _ALLOW_POSTGRES = False
    _install_guard()
    _APPLIED = True
    atexit.register(cleanup)
    return mode


def _explicit_postgres(args: list[str]) -> bool:
    files = [Path(arg).name for arg in args if not arg.startswith("-") and arg.endswith(".py")]
    return bool(files) and all(name in _POSTGRES_FILES for name in files)


def _set_common() -> None:
    os.environ["SUPABASE_URL"] = ""
    os.environ["SUPABASE_KEY"] = ""
    os.environ["GEMINI_ENABLED"] = "false"
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["GEMINI_MODEL"] = ""
    os.environ["API_KEY_PEPPER"] = PEPPER
    os.environ["ENVIRONMENT"] = "development"
    os.environ["COOKIE_SAMESITE"] = "lax"
    os.environ["CORS_ORIGINS"] = "http://localhost:3000,http://testserver"
    os.environ["REQUEST_LIMIT_PROFILE"] = "test"


def cleanup() -> None:
    """Remove the temporary SQLite directory and restore the original socket functions."""
    global _SQLITE_DIR, _ORIGINAL_SOCKETS
    originals = _ORIGINAL_SOCKETS
    _ORIGINAL_SOCKETS = None
    if originals:
        socket.getaddrinfo = originals["getaddrinfo"]
        socket.gethostbyname = originals["gethostbyname"]
        socket.socket.connect = originals["connect"]
        socket.create_connection = originals["create_connection"]
    directory = _SQLITE_DIR
    _SQLITE_DIR = None
    if directory is not None and directory.exists():
        shutil.rmtree(directory, ignore_errors=True)


def _sqlite_url() -> str:
    global _SQLITE_DIR
    directory = Path(tempfile.mkdtemp(prefix="agentshield-test-"))
    _SQLITE_DIR = directory
    return "sqlite+pysqlite:///" + (directory / "suite.sqlite").resolve().as_posix()


def _postgres_url(raw: str) -> str:
    if not raw.strip() or any(character.isspace() for character in raw):
        raise IsolationError("postgres_url_rejected")
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    database = parsed.path.lstrip("/").split("/", 1)[0]
    if (
        parsed.scheme not in {"postgresql", "postgresql+psycopg"}
        or parsed.query
        or parsed.fragment
        or parsed.params
        or host not in {"localhost", "127.0.0.1"}
        or parsed.port != 5433
        or database != "agentshield_test"
        or parsed.username != "agentshield"
        or not parsed.password
        or "supabase" in host
    ):
        raise IsolationError("postgres_url_rejected")
    if parsed.scheme == "postgresql":
        return "postgresql+psycopg://" + raw.removeprefix("postgresql://")
    return raw


def _install_guard() -> None:
    if getattr(socket.getaddrinfo, "_agentshield_test_guard", False):
        return
    global _ORIGINAL_SOCKETS
    original_getaddrinfo = socket.getaddrinfo
    original_gethostbyname = socket.gethostbyname
    original_connect = socket.socket.connect
    original_create_connection = socket.create_connection
    _ORIGINAL_SOCKETS = {
        "getaddrinfo": original_getaddrinfo,
        "gethostbyname": original_gethostbyname,
        "connect": original_connect,
        "create_connection": original_create_connection,
    }

    def guarded_getaddrinfo(host, port, *args, **kwargs):
        if not _is_local(host):
            raise GuardError()
        return original_getaddrinfo(host, port, *args, **kwargs)

    def guarded_gethostbyname(host):
        if not _is_local(host):
            raise GuardError()
        return original_gethostbyname(host)

    def guarded_connect(sock, address):
        if not _destination_allowed(address):
            raise GuardError()
        return original_connect(sock, address)

    def guarded_create_connection(address, *args, **kwargs):
        if not _destination_allowed(address):
            raise GuardError()
        return original_create_connection(address, *args, **kwargs)

    guarded_getaddrinfo._agentshield_test_guard = True
    socket.getaddrinfo = guarded_getaddrinfo
    socket.gethostbyname = guarded_gethostbyname
    socket.socket.connect = guarded_connect
    socket.create_connection = guarded_create_connection


def _is_local(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return isinstance(host, str) and host.strip("[]").lower() in _LOCAL_HOSTS


def _destination_allowed(address: object) -> bool:
    if not _ALLOW_POSTGRES or not isinstance(address, tuple) or len(address) < 2:
        return False
    host, port = address[0], address[1]
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return isinstance(host, str) and isinstance(port, int) and (host.strip("[]").lower(), port) in {
        ("127.0.0.1", 5433),
        ("localhost", 5433),
        ("::1", 5433),
    }
