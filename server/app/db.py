import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_engine = None

SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)


def get_engine():
    """Build the engine (once) from the DATABASE_URL env var.

    Lazy so that importing the app never requires the database
    to be configured; tests override get_db with their own
    session factory.
    """
    global _engine
    if _engine is None:
        url = os.environ["DATABASE_URL"]
        kwargs = {}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        _engine = create_engine(url, pool_pre_ping=True, **kwargs)
        SessionLocal.configure(bind=_engine)
    return _engine


def get_db():
    get_engine()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
