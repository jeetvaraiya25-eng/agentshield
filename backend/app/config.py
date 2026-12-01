"""Load settings from environment variables.

The running API reads this module instead of scattering os.getenv calls.
Database and Gemini values are stored here only. Nothing in this file opens
a database connection or calls Gemini.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Look for a .env file in the backend folder. Missing variables use the defaults below.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    supabase_url: str = ""
    supabase_key: str = ""
    gemini_api_key: str = ""
    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        """Turn "http://localhost:3000,http://127.0.0.1:3000" into a list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def database_configured(self) -> bool:
        """True when DATABASE_URL has a non-empty value. It does not test the connection."""
        return bool(self.database_url.strip())


settings = Settings()
