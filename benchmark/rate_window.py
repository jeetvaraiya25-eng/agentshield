"""Use the production admission budgets for one scenario, then restore the test profile."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager


def restore_test_profile() -> None:
    """Put the process back on the test profile and drop leftover admission keys."""
    os.environ["REQUEST_LIMIT_PROFILE"] = "test"
    _clear_gate()


@contextmanager
def production_budgets() -> Iterator[None]:
    """Evaluate the published production budgets without selecting the production environment."""
    previous = os.environ.get("REQUEST_LIMIT_PROFILE")
    os.environ.pop("REQUEST_LIMIT_PROFILE", None)
    _clear_gate()
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("REQUEST_LIMIT_PROFILE", None)
        else:
            os.environ["REQUEST_LIMIT_PROFILE"] = previous
        _clear_gate()


def _clear_gate() -> None:
    try:
        from app.security.request_limits import gate, verifications
    except Exception:
        return
    with gate._lock:
        gate._keys.clear()
    verifications.reset()
