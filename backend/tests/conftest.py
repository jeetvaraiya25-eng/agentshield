"""Load test isolation before pytest imports any test module."""

from tests.early_isolation import install


install()


def pytest_sessionfinish(session, exitstatus) -> None:
    """Drop the temporary database and restore socket functions after the suite."""
    from tests.early_isolation import cleanup

    cleanup()


def pytest_configure(config) -> None:
    """Confirm the loaded settings are local before a test creates tables."""
    from urllib.parse import urlparse

    from app.config import settings

    assert settings.gemini_enabled is False
    assert settings.gemini_api_key == ""
    assert settings.supabase_url == ""
    assert settings.supabase_key == ""
    assert settings.api_key_pepper == "test-pepper-not-a-secret"
    url = settings.database_url
    if url.startswith("sqlite+pysqlite:///"):
        assert "supabase" not in url
        return
    parsed = urlparse(url)
    assert parsed.hostname in {"127.0.0.1", "localhost"}
    assert parsed.port == 5433
    assert parsed.path.rstrip("/").endswith("agentshield_test")
