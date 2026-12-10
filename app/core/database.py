"""SQLAlchemy engine, sessions and declarative base for ÉLIXIR."""

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.settings import get_settings


class Base(DeclarativeBase):
    """Common metadata for application models and Alembic."""


def _unicode_lower(value: object) -> str:
    """Unicode-aware normalization for SQLite case-insensitive search."""
    return str(value).casefold() if value else ""


def make_engine(database_url: str | None = None) -> Engine:
    """Build an engine with SQLite foreign keys and Unicode search support."""
    url = database_url or get_settings().database_url
    sqlite = url.startswith("sqlite:")
    options = {"connect_args": {"check_same_thread": False, "timeout": 30}} if sqlite else {}
    db_engine = create_engine(url, pool_pre_ping=True, **options)

    if sqlite:

        @event.listens_for(db_engine, "connect")
        def _sqlite_connect(dbapi_connection: object, _connection_record: object) -> None:
            dbapi_connection.create_function("unicode_lower", 1, _unicode_lower, deterministic=True)
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=30000")
            finally:
                cursor.close()

    return db_engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: one transaction scope per request."""
    with SessionLocal() as db:
        yield db
