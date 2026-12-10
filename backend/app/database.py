"""Local connection settings. Production Secrets Manager wiring is a later step."""
import math
import os

from sqlalchemy import URL, create_engine


def database_url():
    if value := os.environ.get("DATABASE_URL"):
        return value
    return URL.create(
        "postgresql+psycopg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "55432")),
        database=os.environ["POSTGRES_DB"],
    )


def _pool_integer(name, default, minimum):
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        raise ValueError(f"{name} must be an integer >= {minimum}") from None
    if value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _pool_timeout():
    try:
        value = float(os.environ.get("DB_POOL_TIMEOUT", "30"))
    except ValueError:
        raise ValueError("DB_POOL_TIMEOUT must be a finite number > 0 seconds") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError("DB_POOL_TIMEOUT must be a finite number > 0 seconds")
    return value


def get_engine():
    # Defaults preserve SQLAlchemy's existing per-process QueuePool behavior.
    # Explicit limits can reserve room for other services and database maintenance.
    return create_engine(
        database_url(), pool_pre_ping=True,
        pool_size=_pool_integer("DB_POOL_SIZE", 5, 1),
        max_overflow=_pool_integer("DB_MAX_OVERFLOW", 10, 0),
        pool_timeout=_pool_timeout(),
        connect_args={"options": "-c timezone=UTC", "connect_timeout": 5},
    )
