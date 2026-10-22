import pytest
from pydantic import ValidationError

from app.core.config import Settings

STRONG_SECRET = "k9V2w7qPz4R8t1Ym6Xc3Nb5Ld0Hf8Js2Ga7Ue4Wq"
POSTGRES = "postgresql+asyncpg://app:pw@db.internal:5432/fn"


def make(**overrides) -> Settings:
    # Ignore the developer's .env so each case is explicit
    return Settings(_env_file=None, **overrides)


def test_environment_defaults_to_production(monkeypatch):
    # conftest sets these for the app under test; a real deploy may not set them at all
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="Refusing to start with ENVIRONMENT='production'"):
        make()


@pytest.mark.parametrize(
    "secret",
    [
        "dev-insecure-secret-key-change-in-production-min-32-chars",
        "change_this_to_a_super_secret_key_at_least_32_characters_long",
        "too-short",
    ],
)
def test_production_refuses_weak_or_public_secret(secret):
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        make(ENVIRONMENT="production", SECRET_KEY=secret, DATABASE_URL=POSTGRES)


def test_production_refuses_sqlite():
    with pytest.raises(ValidationError, match="SQLite"):
        make(ENVIRONMENT="production", SECRET_KEY=STRONG_SECRET, DATABASE_URL="sqlite+aiosqlite:///./fn.db")


def test_any_non_local_environment_is_checked():
    with pytest.raises(ValidationError):
        make(ENVIRONMENT="staging", DATABASE_URL=POSTGRES)


def test_production_starts_with_strong_secret_and_postgres():
    settings = make(ENVIRONMENT="production", SECRET_KEY=STRONG_SECRET, DATABASE_URL=POSTGRES)
    assert settings.ENVIRONMENT == "production"


@pytest.mark.parametrize("env", ["development", "testing"])
def test_local_environments_allow_dev_defaults(env):
    settings = make(ENVIRONMENT=env, DATABASE_URL="sqlite+aiosqlite:///./fn.db")
    assert settings.SECRET_KEY.startswith("dev-insecure")


@pytest.mark.parametrize(
    "given, expected",
    [
        ("postgres://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
        ("postgresql://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
        ("postgresql+asyncpg://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
        ("postgres://u:p@host/db?sslmode=require", "postgresql+asyncpg://u:p@host/db?ssl=require"),
        ("postgresql://u:p@host/db?app=fn&sslmode=require", "postgresql+asyncpg://u:p@host/db?app=fn&ssl=require"),
        ("sqlite+aiosqlite:///./fn.db", "sqlite+aiosqlite:///./fn.db"),
    ],
)
def test_database_url_uses_async_driver(given, expected):
    settings = make(ENVIRONMENT="development", DATABASE_URL=given)
    assert settings.DATABASE_URL == expected


def test_cors_origins_accept_comma_separated_values():
    settings = make(
        ENVIRONMENT="development",
        BACKEND_CORS_ORIGINS="https://fn.vercel.app, https://fn.netlify.app,",
    )
    assert settings.BACKEND_CORS_ORIGINS == ["https://fn.vercel.app", "https://fn.netlify.app"]
