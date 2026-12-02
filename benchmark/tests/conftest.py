"""Apply process isolation before any benchmark test imports the application."""

import sys

if "app.config" in sys.modules or "app.database.connection" in sys.modules or "app.main" in sys.modules:
    raise RuntimeError("settings_initialized_before_isolation")

from benchmark.isolation import apply


apply()


def pytest_sessionfinish(session, exitstatus) -> None:
    from benchmark.isolation import release

    release()
