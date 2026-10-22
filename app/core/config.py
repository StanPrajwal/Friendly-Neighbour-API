from typing import List, Union
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Environments where development conveniences (default secret, SQLite, SQL echo) are allowed
LOCAL_ENVIRONMENTS = {"development", "testing"}

# Secrets that are public (in code or .env.example) and must never sign production tokens
INSECURE_SECRET_KEYS = {
    "dev-insecure-secret-key-change-in-production-min-32-chars",
    "change_this_to_a_super_secret_key_at_least_32_characters_long",
}
MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    # Defaults to production so a deploy that forgets to set it gets the safe behaviour
    ENVIRONMENT: str = "production"
    PROJECT_NAME: str = "Friendly Neighbour API"
    API_V1_STR: str = "/api/v1"

    # Security
    SECRET_KEY: str = "dev-insecure-secret-key-change-in-production-min-32-chars"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/friendly_neighbour"

    # CORS
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:5000",
        "http://127.0.0.1:5000",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Reverse proxies whose X-Forwarded-For header is trusted for client IPs
    TRUSTED_PROXIES: List[str] = []

    @field_validator("BACKEND_CORS_ORIGINS", "TRUSTED_PROXIES", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, list):
            return v
        return []

    @field_validator("DATABASE_URL")
    @classmethod
    def use_async_postgres_driver(cls, v: str) -> str:
        """Accept the postgres:// / postgresql:// URLs that hosts like Render and Railway hand out."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                v = "postgresql+asyncpg://" + v[len(prefix):]
                break
        if v.startswith("postgresql+asyncpg://"):
            # asyncpg takes ssl=..., not libpq's sslmode=...
            v = v.replace("?sslmode=", "?ssl=").replace("&sslmode=", "&ssl=")
        return v

    @model_validator(mode="after")
    def refuse_insecure_production_settings(self) -> "Settings":
        if self.ENVIRONMENT in LOCAL_ENVIRONMENTS:
            return self

        problems = []
        if self.SECRET_KEY in INSECURE_SECRET_KEYS:
            problems.append("SECRET_KEY is a publicly known default; set a random value")
        elif len(self.SECRET_KEY) < MIN_SECRET_KEY_LENGTH:
            problems.append(f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters")
        if self.DATABASE_URL.startswith("sqlite"):
            problems.append("DATABASE_URL points at SQLite; use PostgreSQL (hosted disks are usually wiped on redeploy)")

        if problems:
            raise ValueError(
                f"Refusing to start with ENVIRONMENT={self.ENVIRONMENT!r}: "
                + "; ".join(problems)
                + ". For local work set ENVIRONMENT=development."
            )
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        # Startup errors must not print DATABASE_URL / SECRET_KEY into deploy logs
        hide_input_in_errors=True,
    )


settings = Settings()
