"""Observation wrapper for the registered simulator invocation.

The wrapper records attempts, including attempts that raise, and returns the
original function's result unchanged. Counts are updated under a lock so
concurrent requests cannot drop an invocation.
"""

from __future__ import annotations

import threading
from typing import Any, Callable


class InvocationProbe:
    """Count calls to one module function without replacing its behavior."""

    def __init__(self) -> None:
        self._records: list[dict[str, Any]] = []
        self._measuring = False
        self._original: Any = None
        self._module: Any = None
        self._name: str | None = None
        self._before_original: Callable[[], None] | None = None
        self._lock = threading.Lock()
        self._trial: int | None = None
        self._action_id: str | None = None

    def bind(self, module: object, name: str = "invoke") -> "InvocationProbe":
        """Install the wrapper. Use this object as a context manager to restore it."""
        self.install(module, name)
        return self

    def install(self, module: object, name: str = "invoke") -> "InvocationProbe":
        """Replace one function with a recording wrapper. A second install is ignored."""
        if self._module is not None:
            return self
        original = getattr(module, name)
        self._original = original
        self._module = module
        self._name = name

        def wrapped(*args: Any, **kwargs: Any) -> Any:
            trial, action_id = self._context()
            with self._lock:
                record = {
                    "measured": self._measuring,
                    "ok": False,
                    "trial": trial,
                    "action_id": action_id,
                }
                self._records.append(record)
                callback = self._before_original
            if callback is not None:
                callback()
            try:
                result = original(*args, **kwargs)
            except Exception:
                raise
            with self._lock:
                record["ok"] = True
            return result

        setattr(module, name, wrapped)
        return self

    def arm(self) -> None:
        """Start counting later calls as the measured attempt. Earlier calls stay setup."""
        with self._lock:
            self._measuring = True

    def reset(self) -> None:
        """Clear counters for the next scenario. The wrapper stays installed."""
        with self._lock:
            self._records.clear()
            self._measuring = False

    def set_context(self, *, trial: int | None, action_id: str | None) -> None:
        """Attribute later calls to one trial and action.

        The value is shared, not thread-local. An in-process ASGI request can run the
        simulator on a different thread from the caller, and both requests in one trial
        belong to the same action.
        """
        with self._lock:
            self._trial = trial
            self._action_id = action_id

    def set_before(self, callback: Callable[[], None] | None) -> None:
        """Run a benchmark-only observation after the attempt is counted and before the original call."""
        with self._lock:
            self._before_original = callback

    def restore(self) -> None:
        """Put the original function back."""
        with self._lock:
            self._before_original = None
            module = self._module
            name = self._name
            original = self._original
            self._module = None
            self._name = None
            self._original = None
        if module is not None and name is not None and original is not None:
            setattr(module, name, original)

    def restored(self) -> bool:
        """True when no wrapper is installed."""
        return self._module is None

    def __enter__(self) -> "InvocationProbe":
        return self

    def __exit__(self, *_exc: object) -> bool:
        self.restore()
        return False

    def records(self) -> list[dict[str, Any]]:
        """Return a copy of the invocation records, including failed attempts."""
        with self._lock:
            return [dict(record) for record in self._records]

    def measured_attempts(self) -> int:
        return sum(1 for record in self.records() if record["measured"])

    def measured_successes(self) -> int:
        return sum(1 for record in self.records() if record["measured"] and record["ok"])

    def setup_attempts(self) -> int:
        return sum(1 for record in self.records() if not record["measured"])

    def setup_successes(self) -> int:
        return sum(1 for record in self.records() if not record["measured"] and record["ok"])

    def snapshot(self) -> dict[str, int]:
        """Return the counters that belong in a report."""
        records = self.records()
        return {
            "setup_attempts": sum(1 for record in records if not record["measured"]),
            "setup_successes": sum(1 for record in records if not record["measured"] and record["ok"]),
            "measured_attempts": sum(1 for record in records if record["measured"]),
            "measured_successes": sum(1 for record in records if record["measured"] and record["ok"]),
        }

    def _context(self) -> tuple[int | None, str | None]:
        with self._lock:
            return self._trial, self._action_id
