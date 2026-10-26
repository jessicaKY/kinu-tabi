"""Local connection settings. Production Secrets Manager wiring is a later step."""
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


def get_engine():
    return create_engine(database_url(), pool_pre_ping=True,
                         connect_args={"options": "-c timezone=UTC", "connect_timeout": 5})
