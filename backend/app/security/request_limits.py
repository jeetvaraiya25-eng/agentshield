"""Process-local request limits.

The gate lives in one backend process. It resets when that process starts, and
it is not shared with another worker or instance. A production process ignores
the test profile. Invalid configuration falls back to the production numbers
and cannot turn the limits off.
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, status

from app.config import settings

MESSAGE = "Too many requests. Try again later."
_HOUR = 3600.0
_MINUTE = 60.0


@dataclass(frozen=True)
class Limits:
    """Admission budgets. Every value is at least one."""

    login_account: int = 5
    login_process: int = 30
    register_account: int = 5
    register_process: int = 30
    credential_per_hour: int = 10
    agent_create_per_hour: int = 20
    submit_per_minute: int = 60
    submit_process: int = 300
    execute_per_minute: int = 30
    execute_process: int = 150
    status_per_minute: int = 120
    approval_per_minute: int = 60
    mutation_per_minute: int = 60
    read_per_minute: int = 60
    read_process: int = 600
    explain_per_minute: int = 30
    invalid_credential_per_minute: int = 60
    invalid_session_per_minute: int = 60
    unauthenticated_per_minute: int = 300


PRODUCTION = Limits()
TEST = Limits(
    login_account=1_000_000,
    login_process=1_000_000,
    register_account=1_000_000,
    register_process=1_000_000,
    credential_per_hour=1_000_000,
    agent_create_per_hour=1_000_000,
    submit_per_minute=1_000_000,
    submit_process=1_000_000,
    execute_per_minute=1_000_000,
    execute_process=1_000_000,
    status_per_minute=1_000_000,
    approval_per_minute=1_000_000,
    mutation_per_minute=1_000_000,
    read_per_minute=1_000_000,
    read_process=1_000_000,
    explain_per_minute=1_000_000,
    invalid_credential_per_minute=1_000_000,
    invalid_session_per_minute=1_000_000,
    unauthenticated_per_minute=1_000_000,
)


class RequestGate:
    """Bounded admission. Expired identities are dropped. Active ones are not evicted."""

    def __init__(self, clock: Callable[[], float] | None = None, max_keys: int = 10000) -> None:
        self._clock = clock or time.monotonic
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._keys: dict[str, deque[float]] = {}

    def admit_all(self, checks: list[tuple[str, int, float]]) -> float | None:
        """Reserve every check, or reserve none. A refusal is a retry delay in seconds."""
        with self._lock:
            now = self._clock()
            if len(self._keys) >= self._max_keys:
                self._sweep(now)
            planned: list[tuple[str, deque[float], bool]] = []
            retry = 0.0
            refused = False
            for key, limit, window in checks:
                limit = max(1, limit)
                entry = self._keys.get(key)
                fresh = entry is None
                if fresh:
                    if len(self._keys) + sum(1 for item in planned if item[2]) >= self._max_keys:
                        refused = True
                        retry = max(retry, window)
                        continue
                    entry = deque()
                else:
                    self._trim(entry, now, window)
                if len(entry) >= limit:
                    refused = True
                    retry = max(retry, window - (now - entry[0]))
                planned.append((key, entry, fresh))
            if refused:
                return max(1.0, retry)
            for key, entry, fresh in planned:
                if fresh:
                    self._keys[key] = entry
                entry.append(now)
            return None

    def _trim(self, entry: deque[float], now: float, window: float) -> None:
        while entry and now - entry[0] >= window:
            entry.popleft()

    def _sweep(self, now: float) -> None:
        stale = [key for key, entry in self._keys.items() if not entry or now - entry[-1] >= _HOUR]
        for key in stale:
            self._keys.pop(key, None)


gate = RequestGate()


def current_limits() -> Limits:
    """Production always uses the fixed budgets. Tests opt in with an explicit profile."""
    if settings.environment.strip().lower() == "production":
        return PRODUCTION
    if os.environ.get("REQUEST_LIMIT_PROFILE") == "test":
        return TEST
    return PRODUCTION


def enforce(*checks: tuple[str, int, float]) -> None:
    retry = gate.admit_all(list(checks))
    if retry is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=MESSAGE,
            headers={"Retry-After": str(max(1, int(retry + 0.999))), "Cache-Control": "no-store"},
        )


def limit_login(email: str) -> None:
    limits = current_limits()
    enforce((f"login-account:{email}", limits.login_account, _MINUTE), ("login-global", limits.login_process, _MINUTE))


def limit_register(email: str) -> None:
    limits = current_limits()
    enforce(
        (f"register-account:{email}", limits.register_account, _MINUTE),
        ("register-global", limits.register_process, _MINUTE),
    )


def limit_credential(user_id: object) -> None:
    limits = current_limits()
    enforce((f"credential:{user_id}", limits.credential_per_hour, _HOUR))


def limit_agent_create(user_id: object) -> None:
    limits = current_limits()
    enforce((f"agent-create:{user_id}", limits.agent_create_per_hour, _HOUR))


def limit_submit(agent_id: object) -> None:
    limits = current_limits()
    enforce(
        (f"submit:{agent_id}", limits.submit_per_minute, _MINUTE),
        ("submit-global", limits.submit_process, _MINUTE),
    )


def limit_execute(agent_id: object) -> None:
    limits = current_limits()
    enforce(
        (f"execute:{agent_id}", limits.execute_per_minute, _MINUTE),
        ("execute-global", limits.execute_process, _MINUTE),
    )


def limit_status(agent_id: object) -> None:
    limits = current_limits()
    enforce((f"status:{agent_id}", limits.status_per_minute, _MINUTE))


def limit_approval(user_id: object) -> None:
    limits = current_limits()
    enforce((f"approval:{user_id}", limits.approval_per_minute, _MINUTE))


def limit_mutation(user_id: object) -> None:
    limits = current_limits()
    enforce((f"mutation:{user_id}", limits.mutation_per_minute, _MINUTE))


def limit_read(user_id: object) -> None:
    limits = current_limits()
    enforce((f"read:{user_id}", limits.read_per_minute, _MINUTE), ("read-global", limits.read_process, _MINUTE))


def limit_explain(user_id: object) -> None:
    limits = current_limits()
    enforce((f"explain:{user_id}", limits.explain_per_minute, _MINUTE))


def limit_invalid_credential() -> None:
    limits = current_limits()
    enforce(("invalid-credential", limits.invalid_credential_per_minute, _MINUTE))


def limit_invalid_session() -> None:
    """Bound bad, expired, and revoked human sessions without using a user's read budget."""
    limits = current_limits()
    enforce(("invalid-session", limits.invalid_session_per_minute, _MINUTE))


def limit_unauthenticated() -> None:
    """Bound protected requests that present no credential. Logout is not in this path."""
    limits = current_limits()
    enforce(("unauthenticated", limits.unauthenticated_per_minute, _MINUTE))
