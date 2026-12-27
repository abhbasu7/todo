import os
import sys

# Make the server/ directory importable (the `app` package)
# regardless of the directory pytest is invoked from.
sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)


"""Shared fixtures for the auth tests.

Runs against a throwaway SQLite database (no local Postgres
on the build VM). The tables created here mirror the DES-22
columns for users / identities / sessions; Postgres-specific
types (uuid defaults, citext, timestamptz) are exercised at
integration.
"""
import os
import uuid
from datetime import datetime, timezone

os.environ.setdefault("SESSION_SECRET", "test-session-secret")
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-client-id")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "test-google-secret")
os.environ.setdefault("BASE_URL", "https://todowiz.nanoapp.cc")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.auth import _schema
from app.auth import google as google_module
from app.auth import routes as auth_routes


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine("sqlite:///" + str(tmp_path / "test.db"))
    _schema.metadata.create_all(
        eng, tables=[_schema.users, _schema.identities, _schema.sessions]
    )
    _schema.set_engine(eng)
    yield eng
    _schema.reset_engine()
    eng.dispose()


@pytest.fixture()
def make_user(engine):
    def _make(role="member", email="user@example.com", provider="google",
              subject="sub-1"):
        user_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        with engine.begin() as conn:
            conn.execute(
                _schema.users.insert().values(
                    id=user_id, email=email, display_name="Test User",
                    role=role, created_at=now, last_login_at=None,
                )
            )
            conn.execute(
                _schema.identities.insert().values(
                    id=uuid.uuid4(), user_id=user_id, provider=provider,
                    subject=subject, email=email, created_at=now,
                )
            )
        return user_id

    return _make


@pytest.fixture()
def client(engine):
    app = FastAPI()
    app.include_router(auth_routes.router)
    app.include_router(google_module.router)
    return TestClient(app, base_url="https://testserver")
