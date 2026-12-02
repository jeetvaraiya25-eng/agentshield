"""Collection must ignore a cloud-looking environment and must not connect to it."""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _child(script: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND)
    env["DATABASE_URL"] = "postgresql://agentshield:fictional-password@cloud-example.invalid:5432/postgres"
    env["SUPABASE_URL"] = "https://cloud-example.invalid"
    env["SUPABASE_KEY"] = "fictional-supabase-key"
    env["GEMINI_ENABLED"] = "true"
    env["GEMINI_API_KEY"] = "fictional-gemini-key"
    env["GEMINI_MODEL"] = "fictional-model"
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        cwd=BACKEND,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_running_process_is_already_isolated() -> None:
    import socket

    from app.config import settings

    assert settings.database_url.startswith("sqlite+pysqlite:///")
    assert settings.gemini_enabled is False
    assert settings.gemini_api_key == ""
    assert settings.supabase_url == ""
    assert settings.supabase_key == ""
    assert "cloud-example" not in settings.database_url
    try:
        socket.getaddrinfo("cloud-example.invalid", 5432)
    except OSError as exc:
        assert "blocked" in str(exc)
    else:
        raise AssertionError("cloud lookup was allowed")


def test_cloud_environment_is_replaced_before_settings_import() -> None:
    completed = _child(
        """
        import os, socket
        from tests.early_isolation import install
        install(["tests/test_auth.py"])
        from app.config import settings
        from app.database.connection import engine
        assert settings.database_url.startswith("sqlite+pysqlite:///")
        assert settings.gemini_enabled is False
        assert settings.gemini_api_key == ""
        assert settings.supabase_url == ""
        assert settings.supabase_key == ""
        assert "cloud-example" not in settings.database_url
        assert str(engine.url).startswith("sqlite")
        try:
            socket.getaddrinfo("cloud-example.invalid", 5432)
        except OSError as exc:
            assert "blocked" in str(exc)
        else:
            raise SystemExit("dns allowed")
        print("safe")
        """
    )
    assert completed.returncode == 0, completed.stderr
    assert "safe" in completed.stdout
    assert "fictional-password" not in completed.stdout
    assert "fictional-gemini-key" not in completed.stdout


def test_late_isolation_fails_closed_without_connecting() -> None:
    completed = _child(
        """
        import app.config
        from tests.early_isolation import IsolationError, install
        try:
            install(["tests/test_auth.py"])
        except IsolationError as exc:
            assert exc.code == "settings_initialized_before_isolation"
        else:
            raise SystemExit("isolation did not fail")
        assert "app.database.connection" not in __import__("sys").modules
        print("closed")
        """
    )
    assert completed.returncode == 0, completed.stderr
    assert "closed" in completed.stdout


def test_remote_postgres_target_is_rejected_before_import() -> None:
    completed = _child(
        """
        import os, sys
        os.environ["TEST_DATABASE_URL"] = "postgresql://agentshield:fictional-password@cloud-example.invalid:5432/postgres"
        from tests.early_isolation import IsolationError, install
        try:
            install(["tests/test_postgres_integration.py"])
        except IsolationError as exc:
            assert exc.code == "postgres_url_rejected"
        else:
            raise SystemExit("remote postgres was accepted")
        assert "app.config" not in sys.modules
        print("rejected")
        """
    )
    assert completed.returncode == 0, completed.stderr
    assert "rejected" in completed.stdout
    assert "fictional-password" not in completed.stdout


def test_cleanup_removes_the_temporary_database_and_restores_sockets() -> None:
    completed = _child(
        """
        import os, socket
        from tests.early_isolation import cleanup, install
        install(["tests/test_auth.py"])
        path = os.environ["DATABASE_URL"].removeprefix("sqlite+pysqlite:///")
        directory = os.path.dirname(path)
        assert path.endswith("suite.sqlite")
        assert os.path.isdir(directory)
        assert getattr(socket.getaddrinfo, "_agentshield_test_guard", False)
        cleanup()
        assert not os.path.exists(directory)
        assert not getattr(socket.getaddrinfo, "_agentshield_test_guard", False)
        print("cleanup_ok")
        """
    )
    assert completed.returncode == 0, completed.stderr
    assert "cleanup_ok" in completed.stdout
    assert "fictional-password" not in completed.stdout
    assert "fictional-gemini-key" not in completed.stdout
