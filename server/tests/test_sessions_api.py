"""Sessions API tests (C4).

Same harness as the tasks API tests, plus a fake require_user
that stashes a session row on request.state.session the way
the real dependency does, so the "current" flag is exercised.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.sessions_api import router
from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import AuditLog, Base, User, UserSession


@pytest.fixture()
def db_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    engine.dispose()


@pytest.fixture()
def users(db_factory):
    with db_factory() as db:
        alice = User(email="alice@example.com", role="admin")
        bob = User(email="bob@example.com", role="member")
        db.add_all([alice, bob])
        db.commit()
        return {"alice": alice, "bob": bob}


@pytest.fixture()
def holder(users):
    return {
        "user": users["alice"],
        "csrf_ok": True,
        "auth_ok": True,
        "session": None,
    }


@pytest.fixture()
def client(db_factory, holder):
    app = FastAPI()
    app.include_router(router)

    def override_db():
        db = db_factory()
        try:
            yield db
        finally:
            db.close()

    def fake_user(request: Request):
        if not holder["auth_ok"]:
            raise HTTPException(status_code=401, detail="not authenticated")
        if holder["session"] is not None:
            request.state.session = holder["session"]
        return holder["user"]

    def fake_csrf():
        if not holder["csrf_ok"]:
            raise HTTPException(status_code=403, detail="csrf check failed")
        return None

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_user] = fake_user
    app.dependency_overrides[require_csrf] = fake_csrf
    return TestClient(app)


def _seed_session(db_factory, user, **overrides):
    now = datetime.now(timezone.utc)
    values = {
        "user_id": user.id,
        "token_hash": uuid.uuid4().hex + uuid.uuid4().hex,
        "csrf_hash": uuid.uuid4().hex + uuid.uuid4().hex,
        "created_at": now,
        "last_seen_at": now,
        "expires_at": now + timedelta(days=30),
        "user_agent": "TestAgent/1.0",
        "ip": "192.0.2.1",
    }
    values.update(overrides)
    with db_factory() as db:
        row = UserSession(**values)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def test_list_sessions_live_only_and_scoped(client, db_factory, users):
    now = datetime.now(timezone.utc)
    mine = _seed_session(db_factory, users["alice"])
    _seed_session(
        db_factory, users["alice"], revoked_at=now  # revoked: hidden
    )
    _seed_session(
        db_factory,
        users["alice"],
        expires_at=now - timedelta(days=1),  # expired: hidden
    )
    _seed_session(db_factory, users["bob"])  # another user's: hidden

    resp = client.get("/api/sessions")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [row["id"] for row in body] == [str(mine.id)]
    row = body[0]
    assert row["user_agent"] == "TestAgent/1.0"
    assert row["ip"] == "192.0.2.1"
    assert row["created_at"] is not None
    assert row["last_seen_at"] is not None
    assert row["current"] is False  # nothing stashed by the fake


def test_list_sessions_current_flag(client, db_factory, users, holder):
    older = _seed_session(
        db_factory,
        users["alice"],
        created_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    current = _seed_session(db_factory, users["alice"])
    holder["session"] = {"id": str(current.id)}

    body = client.get("/api/sessions").json()
    flags = {row["id"]: row["current"] for row in body}
    assert flags == {str(current.id): True, str(older.id): False}


def test_revoke_session(client, db_factory, users):
    mine = _seed_session(db_factory, users["alice"])
    resp = client.delete(f"/api/sessions/{mine.id}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == str(mine.id)
    with db_factory() as db:
        row = db.scalar(
            select(UserSession).where(UserSession.id == mine.id)
        )
        assert row.revoked_at is not None
        audits = db.scalars(
            select(AuditLog).where(AuditLog.event == "session_revoked")
        ).all()
        assert len(audits) == 1
        assert audits[0].user_id == users["alice"].id
    # Gone from the list, and a second revoke is a 404.
    assert client.get("/api/sessions").json() == []
    assert client.delete(f"/api/sessions/{mine.id}").status_code == 404


def test_revoke_current_session_allowed(client, db_factory, users, holder):
    current = _seed_session(db_factory, users["alice"])
    holder["session"] = {"id": str(current.id)}
    resp = client.delete(f"/api/sessions/{current.id}")
    assert resp.status_code == 200
    assert resp.json()["current"] is True


def test_revoke_other_users_session_404(client, db_factory, users):
    bobs = _seed_session(db_factory, users["bob"])
    resp = client.delete(f"/api/sessions/{bobs.id}")
    assert resp.status_code == 404
    assert resp.json()["error"] == "not_found"
    with db_factory() as db:
        row = db.scalar(
            select(UserSession).where(UserSession.id == bobs.id)
        )
        assert row.revoked_at is None


def test_revoke_unknown_session_404(client):
    resp = client.delete(f"/api/sessions/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_revoke_csrf_required(client, db_factory, users, holder):
    mine = _seed_session(db_factory, users["alice"])
    holder["csrf_ok"] = False
    resp = client.delete(f"/api/sessions/{mine.id}")
    assert resp.status_code == 403
