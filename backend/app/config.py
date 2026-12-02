"""Load settings from environment variables.

The running API reads this module instead of scattering os.getenv calls.
Database and Gemini values are stored here only. Nothing in this file opens
a database connection or calls Gemini.
"""

from dataclasses import dataclass

from pydantic import BeforeValidator, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing_extensions import Annotated


def _gemini_opt_in(value: object) -> bool:
    """Accept only an explicit true value. Everything else keeps Gemini off."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _bounded_int(value: object, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, str):
        return None
    text = value.strip()
    if not text.isdigit():
        return None
    number = int(text)
    if number < low or number > high:
        return None
    return number


class Settings(BaseSettings):
    # Look for a .env file in the backend folder. Missing variables use the defaults below.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str = ""
    supabase_url: str = ""
    supabase_key: str = ""
    gemini_api_key: str = ""
    # False unless the value is an explicit opt-in. Any other text stays off.
    gemini_enabled: Annotated[bool, BeforeValidator(_gemini_opt_in)] = False
    # Empty until an operator sets a model. The documented recommendation is
    # gemini-3.5-flash-lite. An empty model never constructs a provider client.
    gemini_model: str = ""
    # Parsed only when an explanation is requested. Invalid text disables the
    # provider and leaves the rest of the API running.
    gemini_timeout_seconds: str = "8"
    gemini_max_output_tokens: str = "256"
    gemini_max_output_chars: str = "500"
    # Per-process application limits. They are not Google quotas and are not
    # shared across workers. Values outside the bounds disable generation only.
    # Concurrent calls stay between 1 and 8 so one process cannot open an
    # unbounded number of provider sockets. A person gets 1 to 60 attempts per
    # minute. The process gets 1 to 300. Tracked users stay between 1 and 10000
    # so the in-memory windows cannot grow without a bound.
    gemini_max_concurrent_requests: str = "2"
    gemini_user_requests_per_minute: str = "10"
    gemini_global_requests_per_minute: str = "30"
    gemini_rate_limit_max_users: str = "1000"
    cors_origins: str = "http://localhost:3000"
    # Pepper for HMAC hashes of agent secrets and human session secrets. Empty means auth fails closed.
    api_key_pepper: str = ""
    session_ttl_hours: int = Field(default=12, ge=1)
    # Pending approvals can be decided until created_at plus this many hours.
    # Approved execution is allowed until the server-assigned expires_at, which
    # is the decision time plus this same duration. The two deadlines are separate.
    approval_ttl_hours: int = Field(default=24, ge=1)
    # A claim older than this is reconciled to unknown. It is not run again.
    execution_claim_timeout_seconds: int = Field(default=120, ge=1)
    # One worker's PostgreSQL pool. SQLite ignores these. The maximum checked-out
    # connections for that worker is pool size plus overflow.
    db_pool_size: int = Field(default=5, ge=1, le=20)
    db_max_overflow: int = Field(default=2, ge=0, le=20)
    db_pool_timeout_seconds: int = Field(default=5, ge=1, le=60)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)
    db_statement_timeout_seconds: int = Field(default=10, ge=1, le=60)
    db_lock_timeout_seconds: int = Field(default=3, ge=1, le=30)
    db_pool_recycle_seconds: int = Field(default=300, ge=30, le=3600)
    # Production leaves API documentation off unless this is an explicit true value.
    api_docs_enabled: Annotated[bool, BeforeValidator(_gemini_opt_in)] = False
    environment: str = "development"
    # lax or strict for same-site deployments. none is only valid when cookies are Secure.
    cookie_samesite: str = "lax"

    @model_validator(mode="after")
    def samesite_none_requires_secure(self) -> "Settings":
        choice = self.cookie_samesite.strip().lower()
        if choice not in {"lax", "strict", "none"}:
            raise ValueError("COOKIE_SAMESITE must be lax, strict, or none.")
        object.__setattr__(self, "cookie_samesite", choice)
        secure = self.environment.strip().lower() == "production"
        if choice == "none" and not secure:
            raise ValueError("COOKIE_SAMESITE=none requires ENVIRONMENT=production so cookies are Secure.")
        from app.security.production import validate_production

        validate_production(self)
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Turn "http://localhost:3000,http://127.0.0.1:3000" into a list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def database_configured(self) -> bool:
        """True when DATABASE_URL has a non-empty value. It does not test the connection."""
        return bool(self.database_url.strip())

    def __repr__(self) -> str:
        """Omit connection strings, peppers, and provider keys."""
        return (
            "Settings("
            f"environment={self.environment!r}, "
            f"database_configured={bool(self.database_url.strip())}, "
            f"gemini_enabled={self.gemini_enabled})"
        )

    def gemini_runtime(self) -> tuple["GeminiRuntime | None", str]:
        """Return a usable Gemini configuration, or a fixed reason it is unused.

        This does not construct a client and does not read the key aloud.
        """
        if not self.gemini_enabled:
            return None, "disabled"
        key = self.gemini_api_key.strip()
        model = self.gemini_model.strip()
        if not key:
            return None, "missing_api_key"
        if not model:
            return None, "missing_model"
        timeout = _bounded_int(self.gemini_timeout_seconds, 1, 15)
        tokens = _bounded_int(self.gemini_max_output_tokens, 16, 1024)
        chars = _bounded_int(self.gemini_max_output_chars, 1, 500)
        concurrent = _bounded_int(self.gemini_max_concurrent_requests, 1, 8)
        user_rate = _bounded_int(self.gemini_user_requests_per_minute, 1, 60)
        global_rate = _bounded_int(self.gemini_global_requests_per_minute, 1, 300)
        tracked_users = _bounded_int(self.gemini_rate_limit_max_users, 1, 10000)
        if None in {timeout, tokens, chars, concurrent, user_rate, global_rate, tracked_users}:
            return None, "invalid_configuration"
        return (
            GeminiRuntime(
                api_key=key,
                model=model,
                timeout_milliseconds=timeout * 1000,
                max_output_tokens=tokens,
                max_explanation_chars=chars,
                max_guidance_chars=min(300, chars),
                max_concurrent_requests=concurrent,
                user_requests_per_minute=user_rate,
                global_requests_per_minute=global_rate,
                max_tracked_users=tracked_users,
            ),
            "ready",
        )


@dataclass(frozen=True)
class GeminiRuntime:
    """Values needed to call Gemini. The repr omits the API key."""

    api_key: str
    model: str
    timeout_milliseconds: int
    max_output_tokens: int
    max_explanation_chars: int
    max_guidance_chars: int
    max_concurrent_requests: int = 2
    user_requests_per_minute: int = 10
    global_requests_per_minute: int = 30
    max_tracked_users: int = 1000

    def __repr__(self) -> str:
        return "GeminiRuntime(configured)"


settings = Settings()
