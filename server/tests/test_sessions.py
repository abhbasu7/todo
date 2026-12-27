"""B1: session lifecycle, CSRF, deps, /api/me, logout."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.auth import _schema
from app.auth import sessions as svc
from app.auth.deps import require_admin, require_csrf


def _cookie(token):
    return {"Cookie": f"{svc.COOKIE_NAME}={token}"}


def test_create_and_resolve_user(engine, make_user):
    user_id = make_user()
    token = svc.create_session(user_id, "agent", "127.0.0.1")
    user = svc.get_session_user(token)
    assert user is not None
    assert str(user["id"]) == str(user_id)
    assert user["email"] == "user@example.com"


def test_token_stored_hashed_only(engine, make_user):
    user_id = make_user()
    token = svc.create_session(user_id, "agent", "127.0.0.1")
    with engine.connect() as conn:
        row = conn.execute(select(_schema.sessions)).mappings().one()
    assert row["token_hash"] == svc.hash_token(token)
    assert token not in row["token_hash"]
    assert row["csrf_hash"] == svc.hash_token(svc.derive_csrf_token(token))


def test_unknown_token_rejected(engine, make_user):
    make_user()
    assert svc.get_session_user("no-such-token") is None
    assert svc.get_session_user("") is None
    assert svc.get_session_user(None) is None


def test_revoke_token_and_session(engine, make_user):
    user_id = make_user()
    t1 = svc.create_session(user_id, "a", "1.1.1.1")
    t2 = svc.create_session(user_id, "a", "1.1.1.1")
    svc.revoke_token(t1)
    assert svc.get_session_user(t1) is None
    assert svc.get_session_user(t2) is not None
    session_id = svc.get_session(t2)["id"]
    svc.revoke_session(session_id)
    assert svc.get_session_user(t2) is None


def test_expired_session_rejected(engine, make_user):
    user_id = make_user()
    token = svc.create_session(user_id, "a", "1.1.1.1")
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    with engine.begin() as conn:
        conn.execute(
            update(_schema.sessions).values(expires_at=past)
        )
    assert svc.get_session_user(token) is None


def test_eleventh_session_revokes_oldest(engine, make_user):
    user_id = make_user()
    tokens = [svc.create_session(user_id, "a", "1.1.1.1") for _ in range(11)]
    assert svc.get_session_user(tokens[0]) is None
    for token in tokens[1:]:
        assert svc.get_session_user(token) is not None


def test_last_seen_touched_at_most_hourly(engine, make_user):
    user_id = make_user()
    token = svc.create_session(user_id, "a", "1.1.1.1")
    stale = datetime.now(timezone.utc) - timedelta(hours=2)
    with engine.begin() as conn:
        conn.execute(update(_schema.sessions).values(last_seen_at=stale))
    svc.get_session_user(token)
    with engine.connect() as conn:
        seen = conn.execute(
            select(_schema.sessions.c.last_seen_at)
        ).scalar_one()
    assert _schema.aware(seen) > stale  # touched: it was 2h old
    recent = _schema.aware(seen)
    svc.get_session_user(token)
    with engine.connect() as conn:
        seen2 = conn.execute(
            select(_schema.sessions.c.last_seen_at)
        ).scalar_one()
    assert _schema.aware(seen2) == recent  # not touched again


def test_csrf_verify(engine, make_user):
    user_id = make_user()
    token = svc.create_session(user_id, "a", "1.1.1.1")
    session = svc.get_session(token)
    csrf = svc.derive_csrf_token(token)
    assert svc.verify_csrf(session, csrf)
    assert not svc.verify_csrf(session, "wrong")
    assert not svc.verify_csrf(session, "")
    assert not svc.verify_csrf(session, None)


@pytest.fixture()
def guarded_client(engine):
    app = FastAPI()

    @app.post("/api/guarded")
    def guarded(ok=Depends(require_csrf)):
        return {"status": "ok"}

    @app.get("/api/admin-only")
    def admin_only(user=Depends(require_admin)):
        return {"status": "ok"}

    from app.auth import routes as auth_routes

    app.include_router(auth_routes.router)
    return TestClient(app, base_url="https://testserver")


def test_me_shape_and_csrf_round_trip(engine, make_user, guarded_client):
    user_id = make_user(role="admin", email="boss@example.com")
    token = svc.create_session(user_id, "a", "1.1.1.1")
    resp = guarded_client.get("/api/me", headers=_cookie(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == "admin"
    assert body["user"]["email"] == "boss@example.com"
    assert body["user"]["id"] == str(user_id)
    assert body["identities"] == [
        {
            "provider": "google",
            "subject": "sub-1",
            "email": "boss@example.com",
            "created_at": body["identities"][0]["created_at"],
        }
    ]
    csrf = body["csrf_token"]
    ok = guarded_client.post(
        "/api/guarded",
        headers={**_cookie(token), "X-CSRF-Token": csrf},
    )
    assert ok.status_code == 200
    bad = guarded_client.post(
        "/api/guarded",
        headers={**_cookie(token), "X-CSRF-Token": "nope"},
    )
    assert bad.status_code == 403
    missing = guarded_client.post("/api/guarded", headers=_cookie(token))
    assert missing.status_code == 403


def test_me_requires_session(client):
    assert client.get("/api/me").status_code == 401
    assert client.get(
        "/api/me", headers=_cookie("bogus")
    ).status_code == 401


def test_require_admin(engine, make_user, guarded_client):
    member = make_user(email="m@example.com")
    admin = make_user(role="admin", email="a@example.com", subject="sub-2")
    mt = svc.create_session(member, "a", "1.1.1.1")
    at = svc.create_session(admin, "a", "1.1.1.1")
    assert guarded_client.get(
        "/api/admin-only", headers=_cookie(mt)
    ).status_code == 403
    assert guarded_client.get(
        "/api/admin-only", headers=_cookie(at)
    ).status_code == 200


def test_logout_revokes(engine, make_user, client):
    user_id = make_user()
    token = svc.create_session(user_id, "a", "1.1.1.1")
    resp = client.post("/auth/logout", headers=_cookie(token))
    assert resp.status_code == 200
    assert svc.get_session_user(token) is None
    # idempotent without a session
    assert client.post("/auth/logout").status_code == 200
