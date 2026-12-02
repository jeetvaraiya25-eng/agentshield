"""In-process limits for explanation provider attempts.

The budgets apply to one backend process. They are not shared across workers
and they are not Google API quotas. The gate stores canonical user ids and
monotonic timestamps only. It does not store names, email addresses, action
arguments, prompts, or provider responses.
"""

import threading
import time
from collections import deque
from collections.abc import Callable
from uuid import UUID

WINDOW_SECONDS = 60.0


class ExplanationGate:
    """Concurrency slots plus rolling per-user and process-wide attempt budgets.

    A caller acquires a slot before either budget is reserved. If either budget
    refuses the attempt, the slot is released and neither budget changes.
    Saturated concurrency does not record an attempt. The lock is not held
    while a provider call runs; the caller releases the slot afterwards.
    """

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._active = 0
        self._users: dict[str, deque[float]] = {}
        self._global: deque[float] = deque()

    def begin(
        self,
        user_key: object,
        *,
        concurrency: int,
        user_limit: int,
        global_limit: int,
        max_users: int,
        window: float = WINDOW_SECONDS,
    ) -> str:
        """Reserve one attempt, or return saturated, limited, or tracking_full.

        ``ready`` means the slot is held and both budgets include this attempt.
        The other results hold nothing.
        """
        key = canonical_user_key(user_key)
        with self._lock:
            now = self._clock()
            self._prune(now, window)
            if self._active >= concurrency:
                return "saturated"
            self._active += 1
            reserved = False
            try:
                entry = self._users.get(key)
                if entry is None:
                    if len(self._users) >= max_users:
                        return "tracking_full"
                    entry = deque()
                    self._users[key] = entry
                if len(entry) >= user_limit or len(self._global) >= global_limit:
                    if not entry:
                        self._users.pop(key, None)
                    return "limited"
                entry.append(now)
                self._global.append(now)
                reserved = True
                return "ready"
            finally:
                if not reserved:
                    self._active -= 1

    def release(self) -> None:
        """Return one concurrency slot. Attempt timestamps stay reserved."""
        with self._lock:
            if self._active:
                self._active -= 1

    def reset(self) -> None:
        """Drop windows and slots. Tests use this to isolate one case."""
        with self._lock:
            self._active = 0
            self._users.clear()
            self._global.clear()

    def snapshot(self) -> dict[str, object]:
        """Return counts only. There are no stored prompts or timestamps."""
        with self._lock:
            return {
                "active": self._active,
                "users": len(self._users),
                "global_attempts": len(self._global),
                "user_attempts": {key: len(entry) for key, entry in self._users.items()},
            }

    def _prune(self, now: float, window: float) -> None:
        self._expire(self._global, now, window)
        idle = [key for key, entry in self._users.items() if not self._expire(entry, now, window)]
        for key in idle:
            del self._users[key]

    @staticmethod
    def _expire(entry: deque[float], now: float, window: float) -> int:
        while entry and now - entry[0] >= window:
            entry.popleft()
        return len(entry)


def canonical_user_key(value: object) -> str:
    """Accept only a UUID. Email addresses and other caller text are rejected."""
    if not isinstance(value, str):
        raise ValueError("Explanation rate limits require the server user id.")
    try:
        return str(UUID(value))
    except ValueError:
        raise ValueError("Explanation rate limits require the server user id.") from None


gate = ExplanationGate()
