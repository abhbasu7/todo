"""DB access shared by the auth package.

The data workstream owns app/models.py, app/db.py and the
migrations; those are not on this branch. The table objects
below mirror the DES-22 data model for exactly the tables
auth touches (users, identities, sessions) so the auth code
can be built and tested against the frozen contract. At
integration the coordinator can rewire get_engine() to the
app-wide engine from app.db via set_engine().

All queries built from these tables use bound parameters.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    Text,
    Uuid,
    create_engine,
)

from app.config import get_settings

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("email", String, nullable=False),
    Column("display_name", String),
    Column("role", String, nullable=False),
    Column("created_at", DateTime(timezone=True)),
    Column("last_login_at", DateTime(timezone=True)),
)

identities = Table(
    "identities",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("user_id", Uuid, nullable=False),
    Column("provider", String, nullable=False),
    Column("subject", String, nullable=False),
    Column("email", String, nullable=False),
    Column("created_at", DateTime(timezone=True)),
)

sessions = Table(
    "sessions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("user_id", Uuid, nullable=False),
    Column("token_hash", String, nullable=False),
    Column("csrf_hash", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    Column("user_agent", Text),
    Column("ip", String),
)

_engine = None


def _normalize_url(url: str) -> str:
    # requirements.txt pins psycopg 3; a plain postgresql://
    # DSN would make SQLAlchemy pick the psycopg2 dialect.
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            _normalize_url(get_settings().database_url)
        )
    return _engine


def set_engine(engine) -> None:
    """Integration/test hook: point the auth package at an
    engine built elsewhere (app.db at integration, a throwaway
    database in tests)."""
    global _engine
    _engine = engine


def reset_engine() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def aware(dt):
    """Normalize a DB-returned timestamp to tz-aware UTC.
    Postgres returns aware datetimes; SQLite returns naive
    ones for the same column type."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
