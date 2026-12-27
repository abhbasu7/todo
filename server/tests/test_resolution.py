"""B4: account resolution (DES-22 order) + audit log.

Runs against a throwaway SQLite database created from the
real app.models metadata, with both engine hooks (app.db and
app.auth._schema) pointed at it — the same database the
coordinator's startup wiring produces at integration.
"""
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select

from app import db as db_module
from app import models
from app.auth import _schema
from app.auth import google as google_module
from app.auth import routes as auth_routes
from app.auth import sessions as session_service
from app.auth.resolution import AllowlistDenied, resolve_login

_users = models.User.__table__
_identities = models.Identity.__table__
_allowlist = models.AllowlistEntry.__table__
_audit = models.AuditLog.__table__
_sessions_t = models.UserSession.__table__

UA = "test-agent"
IP = "192.0.2.1"


@pytest.fixture()
def full_engine(tmp_path, monkeypatch):
    eng = create_engine("sqlite:///" + str(tmp_path / "test.db"))
    models.Base.metadata.create_all(eng)
    _schema.set_engine(eng)
    monkeypatch.setattr(db_module, "_engine", eng)
    yield eng
    _schema.reset_engine()
    eng.dispose()


@pytest.fixture()
def full_client(full_engine):
    app = FastAPI()
    app.include_router(auth_routes.router)
    return TestClient(app, base_url="https://testserver")


def _now():
    return datetime.now(timezone.utc)


def add_user(engine, email, role="member", provider="google",
             subject="sub-1"):
    user_id = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            _users.insert().values(
                id=user_id, email=email, display_name="Existing User",
                role=role, created_at=_now(), last_login_at=None,
            )
        )
        conn.execute(
            _identities.insert().values(
                id=uuid.uuid4(), user_id=user_id, provider=provider,
                subject=subject, email=email, created_at=_now(),
            )
        )
    return user_id


def add_allowlist(engine, email):
    with engine.begin() as conn:
        conn.execute(
            _allowlist.insert().values(
                email=email, added_by=None, note=None,
                created_at=_now(),
            )
        )


def audit_rows(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            select(_audit.c.event, _audit.c.user_id, _audit.c.provider)
            .order_by(_audit.c.id.asc())
        ).all()
    return [
        (r.event, str(r.user_id) if r.user_id is not None else None,
         r.provider)
        for r in rows
    ]


def get_user(engine, user_id):
    with engine.connect() as conn:
        return conn.execute(
            select(_users).where(_users.c.id == user_id)
        ).mappings().first()


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(
            select(func.count()).select_from(table)
        ).scalar()


def test_known_identity_logs_in(full_engine):
    uid = add_user(full_engine, "user@example.com", subject="g-sub-1")
    result = resolve_login("google", "g-sub-1", "user@example.com", UA, IP)
    assert result["user_id"] == str(uid)
    user = session_service.get_session_user(result["token"])
    assert user is not None and user["email"] == "user@example.com"
    assert get_user(full_engine, uid)["last_login_at"] is not None
    assert audit_rows(full_engine) == [
        ("login_success", str(uid), "google")
    ]
    assert count(full_engine, _users) == 1


def test_email_match_links_identity(full_engine):
    uid = add_user(full_engine, "user@example.com", subject="g-sub-1")
    result = resolve_login("github", "777", "user@example.com", UA, IP)
    assert result["user_id"] == str(uid)
    assert count(full_engine, _users) == 1
    assert count(full_engine, _identities) == 2
    with full_engine.connect() as conn:
        linked = conn.execute(
            select(_identities).where(
                _identities.c.provider == "github"
            )
        ).mappings().first()
    assert linked["subject"] == "777"
    assert linked["user_id"] == uid
    assert audit_rows(full_engine) == [
        ("identity_linked", str(uid), "github"),
        ("login_success", str(uid), "github"),
    ]


def test_allowlist_creates_member(full_engine):
    existing = add_user(full_engine, "first@example.com")
    add_allowlist(full_engine, "new@example.com")
    result = resolve_login("google", "g-new", "new@example.com", UA, IP)
    new_id = uuid.UUID(result["user_id"])
    assert new_id != existing
    row = get_user(full_engine, new_id)
    assert row["role"] == "member"
    assert row["email"] == "new@example.com"
    assert row["last_login_at"] is not None
    assert session_service.get_session_user(result["token"]) is not None
    assert audit_rows(full_engine) == [
        ("account_created", str(new_id), "google"),
        ("login_success", str(new_id), "google"),
    ]


def test_first_user_becomes_admin(full_engine):
    add_allowlist(full_engine, "admin@example.com")
    result = resolve_login("github", "1", "admin@example.com", UA, IP)
    row = get_user(full_engine, uuid.UUID(result["user_id"]))
    assert row["role"] == "admin"
    assert audit_rows(full_engine) == [
        ("account_created", result["user_id"], "github"),
        ("login_success", result["user_id"], "github"),
    ]


def test_allowlist_email_match_is_case_insensitive(full_engine):
    add_allowlist(full_engine, "Admin@Example.com")
    result = resolve_login("google", "g-1", "admin@example.com", UA, IP)
    assert get_user(full_engine, uuid.UUID(result["user_id"])) is not None


def test_denied_audits_and_creates_nothing(full_engine):
    add_user(full_engine, "someone@example.com")
    with pytest.raises(AllowlistDenied):
        resolve_login("google", "g-x", "stranger@example.com", UA, IP)
    assert audit_rows(full_engine) == [
        ("allowlist_denied", None, "google")
    ]
    assert count(full_engine, _users) == 1
    assert count(full_engine, _identities) == 1
    assert count(full_engine, _sessions_t) == 0


def test_denied_google_callback_redirects_and_audits(
    full_engine, monkeypatch
):
    """End to end: a Google sign-in whose email is not invited
    lands back in the app (302 to /?error=not_invited) instead
    of a bare error page, and the allowlist_denied audit row
    written inside resolve_login is still there."""
    app = FastAPI()
    app.include_router(auth_routes.router)
    app.include_router(google_module.router)
    client = TestClient(app, base_url="https://testserver")

    login = client.get("/auth/google/login", follow_redirects=False)
    assert login.status_code == 302
    state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]

    monkeypatch.setattr(
        google_module, "exchange_code",
        lambda code, verifier: {"id_token": "fake-token"},
    )
    monkeypatch.setattr(google_module, "fetch_jwks", lambda: {})
    monkeypatch.setattr(
        google_module, "verify_id_token",
        lambda token, jwks, client_id, nonce: {
            "sub": "g-stranger",
            "email": "stranger@example.com",
            "email_verified": True,
        },
    )
    resp = client.get(
        f"/auth/google/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/?error=not_invited")
    assert "todowiz_session" not in resp.headers.get("set-cookie", "")
    assert audit_rows(full_engine) == [
        ("allowlist_denied", None, "google")
    ]
    assert count(full_engine, _users) == 0
    assert count(full_engine, _sessions_t) == 0


def test_logout_is_audited(full_engine, full_client):
    uid = add_user(full_engine, "user@example.com")
    token = session_service.create_session(uid, UA, IP)
    resp = full_client.post(
        "/auth/logout",
        headers={"Cookie": f"todowiz_session={token}"},
    )
    assert resp.status_code == 200
    assert session_service.get_session_user(token) is None
    assert audit_rows(full_engine) == [("logout", str(uid), None)]
