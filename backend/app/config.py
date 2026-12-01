"""Load settings from environment variables.

The running API reads this module instead of scattering os.getenv calls.
Database and Gemini values are stored here only. Nothing in this file opens
a database connection or calls Gemini.
"""

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Look for a .env file in the backend folder. Missing variables use the defaults below.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    supabase_url: str = ""
    supabase_key: str = ""
    gemini_api_key: str = ""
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
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Turn "http://localhost:3000,http://127.0.0.1:3000" into a list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def database_configured(self) -> bool:
        """True when DATABASE_URL has a non-empty value. It does not test the connection."""
        return bool(self.database_url.strip())


settings = Settings()
