"""Temporary benchmark-only patches. Every patch is restored on exit and on failure."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


_RESTORERS: list = []


def restore_all() -> None:
    """Run every patch that is still installed. A second call does nothing."""
    while _RESTORERS:
        restore = _RESTORERS.pop()
        restore()


@contextmanager
def block_policy_after_claim(policy_id: str) -> Iterator[None]:
    """Change one stored policy to BLOCK on the post-claim decision read.

    The first decision read stays on the real policy. The second read, which is
    the execution recheck, stores BLOCK and then calls the real evaluator.
    """
    import app.security.executor as executor
    from uuid import UUID

    from app.database.models import Policy

    original = executor._current_decision
    calls = {"count": 0}
    restored = {"done": False}

    def wrapped(db, action):
        calls["count"] += 1
        if calls["count"] >= 2:
            policy = db.get(Policy, UUID(policy_id))
            if policy is None:
                raise RuntimeError("policy_missing")
            policy.effect = "BLOCK"
            db.flush()
        return original(db, action)

    def restore() -> None:
        if restored["done"]:
            return
        restored["done"] = True
        executor._current_decision = original

    executor._current_decision = wrapped
    _RESTORERS.append(restore)
    try:
        yield
    finally:
        restore()
        if restore in _RESTORERS:
            _RESTORERS.remove(restore)


@contextmanager
def fail_next_invocation(probe, exception: BaseException) -> Iterator[None]:
    """Raise one executor exception from the invocation wrapper, then remove the hook."""
    armed = {"pending": True}

    def callback() -> None:
        if not armed["pending"]:
            return
        armed["pending"] = False
        raise exception

    probe.set_before(callback)
    try:
        yield
    finally:
        probe.set_before(None)
