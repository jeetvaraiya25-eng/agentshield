"""Isolate SDK tests before they import the FastAPI application."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from tests.early_isolation import install


install()


def pytest_sessionfinish(session, exitstatus) -> None:
    from tests.early_isolation import cleanup

    cleanup()
