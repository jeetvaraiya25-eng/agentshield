"""Login admission that does not let one client spend another client's budget.

Failures are remembered per client and per account. A large number of failures
on one account stops clients that have already failed, while a client with no
recent failures can still use a small clean-slot reserve. Password verification
is separately capped and is not queued.
"""

from __future__ import annotations

from fastapi import HTTPException, status

from app.security import request_limits
from app.security.request_limits import MESSAGE, Reservation

_MINUTE = 60.0
_FAILURE_WINDOW = 600.0


def too_many(retry: float) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=MESSAGE,
        headers={"Retry-After": str(max(1, int(retry + 0.999))), "Cache-Control": "no-store"},
    )


def _budget_key(email: str) -> str:
    return f"login-account-budget:{email}"


def _client_failures(client_id: str) -> int:
    return request_limits.gate.count(f"login-client-fail:{client_id}", _FAILURE_WINDOW)


def _account_hot(email: str) -> bool:
    limits = request_limits.current_limits()
    return request_limits.gate.count(_budget_key(email), _FAILURE_WINDOW) >= limits.login_account_failures


def _failure_block(email: str, client_id: str, recognized: bool) -> float | None:
    limits = request_limits.current_limits()
    client_failures = _client_failures(client_id)
    if client_failures >= limits.login_client_failures:
        return request_limits.gate.retry_for(f"login-client-fail:{client_id}", _FAILURE_WINDOW)
    if _account_hot(email) and (client_failures > 0 or not recognized):
        return request_limits.gate.retry_for(_budget_key(email), _FAILURE_WINDOW)
    return None


def reserve_login(email: str, client_id: str, recognized: bool = False) -> Reservation:
    """Reserve one password verification, or refuse before any hash check.

    `recognized` means this client id previously completed authentication for
    this email. It is not a trusted-device proof. A fresh client cannot use it.
    """
    blocked = _failure_block(email, client_id, recognized)
    if blocked is not None:
        raise too_many(blocked)
    limits = request_limits.current_limits()
    checks = [
        (f"login-client-attempt:{client_id}", limits.login_account, _MINUTE),
        ("login-global", limits.login_process, _MINUTE),
    ]
    if _account_hot(email):
        checks.append((f"login-clean:{email}", limits.login_clean_slots, _FAILURE_WINDOW))
    else:
        checks.append((_budget_key(email), limits.login_account_failures, _FAILURE_WINDOW))
    reserved = request_limits.gate.reserve(checks)
    if isinstance(reserved, float):
        raise too_many(reserved)
    return reserved


def retract_login(reservation: Reservation) -> None:
    request_limits.gate.retract(reservation)


def record_login_failure(email: str, client_id: str) -> None:
    """Remember a completed wrong password for this client. The account budget stamp stays reserved."""
    limits = request_limits.current_limits()
    request_limits.gate.mark(f"login-client-fail:{client_id}", _FAILURE_WINDOW, limits.login_client_failures)


def release_account_budget(reservation: Reservation, email: str) -> None:
    """A correct password does not consume the account guessing budget."""
    key = _budget_key(email)
    if key not in reservation.keys:
        return
    request_limits.gate.retract(Reservation(reservation.stamp, (key,)))


def acquire_verification() -> None:
    if not request_limits.verifications.acquire():
        raise too_many(1)


def release_verification() -> None:
    request_limits.verifications.release()
