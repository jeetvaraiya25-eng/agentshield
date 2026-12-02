"""Process isolation applied before the application is imported.

Importing this module does not import the FastAPI application.
"""

from __future__ import annotations

import atexit
import os
import socket
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path


PEPPER = "benchmark-pepper-not-a-secret"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_STATE: "IsolationState | None" = None
_ORIGINAL_SOCKETS: dict | None = None


class GuardError(OSError):
    """Raised when benchmark code tries to use a network destination that is not allowed."""

    def __init__(self) -> None:
        super().__init__("benchmark blocked a non-local network operation")


class IsolationError(RuntimeError):
    """Raised when loaded settings do not match the isolated benchmark process."""

    def __init__(self, code: str, details: dict | None = None) -> None:
        self.code = code
        self.details = details or {}
        super().__init__(code)


@dataclass
class IsolationState:
    """Paths and counters for one benchmark process. The database URL is not for reports."""

    directory: Path
    database: Path
    url: str
    pepper: str
    blocked: int = 0
    blocked_connections: int = 0
    mode: str = "sqlite"
    allowed_connect: set[tuple[str, int]] = field(default_factory=set)


def current() -> IsolationState:
    """Return the isolation state for this process."""
    if _STATE is None:
        raise IsolationError("isolation_not_applied")
    return _STATE


def configured() -> bool:
    """True after apply() has set the environment for this process."""
    return _STATE is not None


def apply_postgres() -> IsolationState:
    """Point this process at the explicit local PostgreSQL URL and install the network guard.

    The URL is read only from BENCHMARK_POSTGRES_URL. DATABASE_URL and backend/.env are not fallbacks.
    """
    global _STATE
    if _STATE is not None:
        raise IsolationError("isolation_already_applied")
    from benchmark.postgres_url import explicit_postgres_url

    url = explicit_postgres_url()
    directory = Path(tempfile.mkdtemp(prefix="agentshield-benchmark-pg-"))
    state = IsolationState(
        directory=directory,
        database=directory / "unused",
        url=url,
        pepper=PEPPER,
        mode="postgresql",
        allowed_connect={("127.0.0.1", 5433), ("localhost", 5433), ("::1", 5433)},
    )
    _replace_environment(state)
    os.environ.pop("BENCHMARK_POSTGRES_URL", None)
    _install_guard(state)
    _STATE = state
    atexit.register(release)
    return state


def connection_allowed(address: object) -> bool:
    """Return whether this process may open a socket to the address."""
    return _destination_allowed(address, current())


def apply() -> IsolationState:
    """Set an isolated SQLite environment and install the network guard.

    Calling this again returns the same state. It must run before app.config is imported.
    """
    global _STATE
    if _STATE is not None:
        return _STATE
    directory = Path(tempfile.mkdtemp(prefix="agentshield-benchmark-"))
    database = directory / "sequential.db"
    url = "sqlite+pysqlite:///" + database.resolve().as_posix()
    state = IsolationState(directory=directory, database=database, url=url, pepper=PEPPER)
    _replace_environment(state)
    _install_guard(state)
    _STATE = state
    atexit.register(release)
    return state


def release() -> None:
    """Restore socket functions and remove this process's temporary directory."""
    global _STATE, _ORIGINAL_SOCKETS
    originals = _ORIGINAL_SOCKETS
    _ORIGINAL_SOCKETS = None
    if originals:
        socket.getaddrinfo = originals["getaddrinfo"]
        socket.gethostbyname = originals["gethostbyname"]
        socket.socket.connect = originals["connect"]
        socket.create_connection = originals["create_connection"]
    state = _STATE
    _STATE = None
    if state is not None and state.directory.exists():
        discard(state.directory)


def discard(directory: Path) -> bool:
    """Remove a temporary directory. Return True when it is gone."""
    import shutil

    shutil.rmtree(directory, ignore_errors=False)
    return not directory.exists()


def _replace_environment(state: IsolationState) -> None:
    """Override process settings so a developer shell cannot select the cloud database."""
    os.environ.pop("TEST_DATABASE_URL", None)
    os.environ["DATABASE_URL"] = state.url
    os.environ["SUPABASE_URL"] = ""
    os.environ["SUPABASE_KEY"] = ""
    os.environ["GEMINI_ENABLED"] = "false"
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["GEMINI_MODEL"] = ""
    os.environ["API_KEY_PEPPER"] = state.pepper
    os.environ["ENVIRONMENT"] = "development"
    os.environ["COOKIE_SAMESITE"] = "lax"
    os.environ["CORS_ORIGINS"] = "http://localhost:3000,http://testserver"
    os.environ["APPROVAL_TTL_HOURS"] = "24"
    os.environ["EXECUTION_CLAIM_TIMEOUT_SECONDS"] = "120"
    os.environ["REQUEST_LIMIT_PROFILE"] = "test"


def _install_guard(state: IsolationState) -> None:
    """Reject external name lookups and socket connections for the rest of this process.

    SQLite mode allows no TCP connection. PostgreSQL mode allows only the approved
    local database destination. psycopg may still open sockets through libpq.
    """
    if getattr(socket.getaddrinfo, "_agentshield_benchmark_guard", False):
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
    guard_lock = threading.Lock()

    def guarded_getaddrinfo(host, port, *args, **kwargs):
        if not _is_local(host):
            with guard_lock:
                state.blocked += 1
            raise GuardError()
        return original_getaddrinfo(host, port, *args, **kwargs)

    def guarded_gethostbyname(host):
        if not _is_local(host):
            with guard_lock:
                state.blocked += 1
            raise GuardError()
        return original_gethostbyname(host)

    def guarded_connect(sock, address):
        if not _destination_allowed(address, state):
            with guard_lock:
                state.blocked_connections += 1
            raise GuardError()
        return original_connect(sock, address)

    def guarded_create_connection(address, *args, **kwargs):
        if not _destination_allowed(address, state):
            with guard_lock:
                state.blocked_connections += 1
            raise GuardError()
        return original_create_connection(address, *args, **kwargs)

    guarded_getaddrinfo._agentshield_benchmark_guard = True
    guarded_connect._agentshield_benchmark_guard = True
    socket.getaddrinfo = guarded_getaddrinfo
    socket.gethostbyname = guarded_gethostbyname
    socket.socket.connect = guarded_connect
    socket.create_connection = guarded_create_connection


def _is_local(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    return host.strip("[]").lower() in _LOCAL_HOSTS


def _destination_allowed(address: object, state: IsolationState) -> bool:
    """Allow a TCP destination only when this process has an explicit local database target."""
    if not isinstance(address, tuple) or len(address) < 2:
        return False
    host = address[0]
    port = address[1]
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str) or not isinstance(port, int):
        return False
    return (host.strip("[]").lower(), port) in state.allowed_connect
