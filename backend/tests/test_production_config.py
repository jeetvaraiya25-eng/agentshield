"""Production configuration, headers, and CORS. These tests do not connect."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import DisconnectionError

from app.config import Settings
from app.database.connection import (
    PostgresSessionTimeoutError,
    _on_postgres_checkout,
    engine_for_url,
    postgres_connect_args,
)
from app.main import app, documentation_urls
from app.security.production import ProductionConfigurationError, trusted_root_certificate, validate_production

client = TestClient(app)


def _root_file(tmp_path, monkeypatch, name="prod-ca.crt"):
    path = tmp_path / name
    path.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")
    monkeypatch.setenv("PGSSLROOTCERT", str(path))
    return path


class _Candidate:
    def __init__(self, **values):
        self.environment = "production"
        self.api_key_pepper = "p" * 40
        self.database_url = (
            "postgresql+psycopg://app:fictional-password@db.example.invalid:5432/postgres?sslmode=verify-full"
        )
        self.cors_origins = "https://app.example.invalid"
        self.cookie_samesite = "lax"
        for key, value in values.items():
            setattr(self, key, value)


def test_unsafe_production_values_fail_closed_without_connecting(monkeypatch, tmp_path):
    calls = {"engine": 0}

    def refuse(*_args, **_kwargs):
        calls["engine"] += 1
        raise AssertionError("engine created")

    monkeypatch.setattr("sqlalchemy.create_engine", refuse)
    for candidate in (
        _Candidate(api_key_pepper="test-pepper-not-a-secret"),
        _Candidate(api_key_pepper="short"),
        _Candidate(database_url="sqlite+pysqlite:///tmp/agent.sqlite"),
        _Candidate(
            database_url="postgresql://app:fictional-password@db.example.invalid:5432/postgres?sslmode=require"
        ),
        _Candidate(
            database_url=(
                "postgresql://app:fictional-password@db.example.invalid:5432/postgres"
                "?sslmode=verify-full&sslmode=disable"
            )
        ),
        _Candidate(
            database_url=(
                "postgresql://app:fictional-password@db.example.invalid:5432/postgres"
                "?sslmode=verify-full&hostaddr=203.0.113.10"
            )
        ),
        _Candidate(
            database_url=(
                "postgresql://app:fictional-password@db.example.invalid:5432/postgres"
                "?SSLMODE=disable"
            )
        ),
        _Candidate(cors_origins="*"),
        _Candidate(cors_origins="http://app.example.invalid"),
    ):
        try:
            validate_production(candidate)
        except ProductionConfigurationError as exc:
            assert "fictional-password" not in exc.code
            assert "://" not in exc.code
        else:
            raise AssertionError("unsafe production configuration was accepted")
    monkeypatch.setenv("REQUEST_LIMIT_PROFILE", "test")
    try:
        validate_production(_Candidate())
    except ProductionConfigurationError as exc:
        assert exc.code == "production_rate_profile_rejected"
    else:
        raise AssertionError("the test rate profile was accepted")
    validate_production(_Candidate(environment="development", api_key_pepper="short", database_url="sqlite://"))
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("API_KEY_PEPPER", "test-pepper-not-a-secret")
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///tmp/agentshield-production-check.sqlite")
    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None)
    rendered = str(raised.value) + repr(raised.value)
    assert ("test-pepper" in rendered or "sqlite" in rendered or "postgresql" in rendered) is False
    messages = [str(item.get("msg", "")) for item in raised.value.errors()]
    assert any(message.startswith("Value error, production_") or message.startswith("production_") for message in messages)
    monkeypatch.delenv("REQUEST_LIMIT_PROFILE", raising=False)
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    try:
        validate_production(_Candidate())
    except ProductionConfigurationError as exc:
        assert exc.code == "production_tls_rejected"
        assert "fictional-password" not in exc.code
    else:
        raise AssertionError("production was accepted without a trusted CA file")
    monkeypatch.setenv("PGSSLROOTCERT", "system")
    with pytest.raises(ProductionConfigurationError) as system_store:
        validate_production(_Candidate())
    assert system_store.value.code == "production_tls_rejected"
    monkeypatch.setenv("PGSSLROOTCERT", "prod-ca.crt")
    with pytest.raises(ProductionConfigurationError):
        validate_production(_Candidate())
    root = _root_file(tmp_path, monkeypatch)
    with pytest.raises(ProductionConfigurationError) as url_root:
        validate_production(
            _Candidate(
                database_url=(
                    "postgresql://app:fictional-password@db.example.invalid:5432/postgres"
                    "?sslmode=verify-full&sslrootcert=/tmp/rejected.crt"
                )
            )
        )
    assert url_root.value.code == "production_tls_rejected"
    assert "rejected.crt" not in url_root.value.code
    assert str(root) not in url_root.value.code
    validate_production(_Candidate())
    assert trusted_root_certificate() == str(root)
    secret_url = "postgresql+psycopg://app:fictional-password@db.example.invalid:5432/postgres?sslmode=require"
    with pytest.raises(ValidationError) as hidden:
        Settings(
            _env_file=None,
            environment="production",
            api_key_pepper="p" * 40,
            database_url=secret_url,
            cors_origins="https://app.example.invalid",
            gemini_api_key="fictional-gemini-key",
        )
    hidden_text = str(hidden.value) + repr(hidden.value)
    leaked = "fictional-password" in hidden_text or "fictional-gemini-key" in hidden_text or "postgresql" in hidden_text
    assert leaked is False
    with pytest.raises(ValidationError) as pooled:
        Settings(
            _env_file=None,
            db_pool_size=0,
            database_url=secret_url,
            api_key_pepper="p" * 40,
            gemini_api_key="fictional-gemini-key",
        )
    pooled_text = str(pooled.value) + repr(pooled.value)
    assert ("fictional-password" in pooled_text or "fictional-gemini-key" in pooled_text) is False
    started = Settings(
        _env_file=None,
        environment="production",
        api_key_pepper="p" * 40,
        database_url="postgresql+psycopg://app:fictional-password@db.example.invalid:5432/postgres?sslmode=verify-full",
        cors_origins="https://app.example.invalid",
        gemini_enabled="maybe",
        gemini_api_key="fictional-gemini-key",
    )
    assert started.gemini_enabled is False
    assert started.gemini_runtime()[0] is None
    assert ("fictional" in repr(started)) is False
    assert calls["engine"] == 0


def test_postgres_pool_defaults_do_not_apply_to_sqlite(monkeypatch, tmp_path):
    assert postgres_connect_args()["connect_timeout"] == 5
    assert postgres_connect_args()["options"] == "-c statement_timeout=10000 -c lock_timeout=3000"
    assert "sslmode" not in postgres_connect_args()
    assert "sslrootcert" not in postgres_connect_args()
    from app.config import settings

    monkeypatch.setattr(settings, "environment", "production")
    assert postgres_connect_args()["sslmode"] == "verify-full"
    assert "sslrootcert" not in postgres_connect_args()
    root = _root_file(tmp_path, monkeypatch)
    secured = postgres_connect_args()
    assert secured["sslmode"] == "verify-full"
    assert secured["sslrootcert"] == str(root)
    assert "sslrootcert" not in secured["options"]
    engine = engine_for_url(
        "postgresql+psycopg://app:fictional-password@127.0.0.1:5433/agentshield_test?sslmode=verify-full"
    )
    assert engine.pool.size() == 5
    assert type(engine.pool).__name__ == "QueuePool"
    engine.dispose()
    sqlite_engine = engine_for_url("sqlite+pysqlite:///:memory:")
    assert type(sqlite_engine.pool).__name__ != "QueuePool"
    with sqlite_engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT 1").scalar() == 1
    sqlite_engine.dispose()


def test_timeout_initialization_failure_does_not_reveal_credentials():
    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, *_args):
            raise RuntimeError("postgresql://app:fictional-password@db.example.invalid/postgres")

    class _Connection:
        autocommit = False

        class info:
            from psycopg.pq import TransactionStatus

            transaction_status = TransactionStatus.IDLE

        def cursor(self):
            return _Cursor()

        def rollback(self):
            return None

    with pytest.raises(PostgresSessionTimeoutError) as raised:
        from app.database.connection import apply_postgres_session_timeouts

        apply_postgres_session_timeouts(_Connection())
    assert str(raised.value) == "postgres_session_timeout_rejected"
    assert "fictional-password" not in str(raised.value)
    with pytest.raises(DisconnectionError) as checkout:
        _on_postgres_checkout(_Connection(), None, None)
    assert str(checkout.value) == "postgres_session_timeout_rejected"
    assert "fictional-password" not in str(checkout.value)

    class _MismatchCursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, *_args):
            return None

        def fetchone(self):
            return ("1s", "1s")

    class _Mismatch:
        autocommit = False

        class info:
            from psycopg.pq import TransactionStatus

            transaction_status = TransactionStatus.IDLE

        def cursor(self):
            return _MismatchCursor()

    with pytest.raises(PostgresSessionTimeoutError) as mismatch:
        from app.database.connection import apply_postgres_session_timeouts

        apply_postgres_session_timeouts(_Mismatch())
    assert str(mismatch.value) == "postgres_session_timeout_rejected"


def test_documentation_and_security_headers():
    assert documentation_urls("development", False)["openapi_url"] == "/openapi.json"
    assert documentation_urls("production", False) == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }
    assert documentation_urls("production", True)["docs_url"] == "/docs"
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "service": "agentshield-api"}
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert "strict-transport-security" not in health.headers
    assert client.get("/openapi.json").status_code == 200
    allowed = client.options(
        "/auth/login",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    exposed = client.get("/health", headers={"Origin": "http://localhost:3000"})
    exposed_names = exposed.headers["access-control-expose-headers"].lower()
    assert "x-next-cursor" in exposed_names
    assert "retry-after" in exposed_names
    rejected = client.options(
        "/auth/login",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in rejected.headers


def test_error_responses_keep_cors_and_security_headers(monkeypatch):
    from app.database.connection import Base, engine

    Base.metadata.create_all(engine)
    origin = {"Origin": "http://localhost:3000"}
    anonymous = TestClient(app)
    _assert_browser_error(anonymous.get("/agents", headers=origin), 401)
    from fastapi import HTTPException

    def limited() -> None:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again later.",
            headers={"Retry-After": "1", "Cache-Control": "no-store"},
        )

    monkeypatch.setattr("app.security.dependencies.limit_unauthenticated", limited)
    limited_response = anonymous.get("/agents", headers=origin)
    _assert_browser_error(limited_response, 429)
    assert "retry-after" in limited_response.headers["access-control-expose-headers"].lower()
    anonymous.close()

    registered = client.post(
        "/auth/register",
        headers={**origin, "Content-Type": "application/json"},
        json={"email": "phase18e-cors@example.com", "name": "CORS", "password": "password-should-stay-hidden"},
    )
    assert registered.status_code == 201, registered.status_code
    forbidden = client.post("/agents", headers={**origin, "Content-Type": "application/json"}, json={"name": "agent"})
    _assert_browser_error(forbidden, 403)
    oversized = b'{"password":"password-should-stay-hidden","pad":"' + (b"a" * 70000) + b'"}'
    too_large = client.post(
        "/auth/login",
        headers={**origin, "Content-Type": "application/json"},
        content=oversized,
    )
    _assert_browser_error(too_large, 413)
    assert "password-should-stay-hidden" not in too_large.text
    invalid = client.post(
        "/auth/login",
        headers={**origin, "Content-Type": "application/json"},
        json={"email": "owner@example.com", "password": "password-should-stay-hidden" + ("x" * 200)},
    )
    _assert_browser_error(invalid, 422)
    assert "password-should-stay-hidden" not in invalid.text
    monkeypatch.setattr("app.database.connection.SessionLocal", None)
    unavailable = client.get("/dashboard", headers=origin)
    _assert_browser_error(unavailable, 503)
    assert "configured" in unavailable.text


def _assert_browser_error(response, status_code: int) -> None:
    assert response.status_code == status_code
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in response.headers["cache-control"]
