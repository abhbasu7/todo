"""Admin allowlist API tests (C4).

Same harness as the tasks API tests: dependency_overrides
fakes for require_admin / require_csrf against a throwaway
sqlite database.
"""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.admin import router
from app.auth.deps import require_admin, require_csrf
from app.db import get_db
from app.models import AllowlistEntry, AuditLog, Base, User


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
    return {"user": users["alice"], "csrf_ok": True}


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

    def fake_admin():
        user = holder["user"]
        if user.role != "admin":
            raise HTTPException(
                status_code=403,
                detail={"error": "forbidden", "detail": "admin role required"},
            )
        return user

    def fake_csrf():
        if not holder["csrf_ok"]:
            raise HTTPException(status_code=403, detail="csrf check failed")
        return None

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_admin] = fake_admin
    app.dependency_overrides[require_csrf] = fake_csrf
    return TestClient(app)


def _audit_events(db_factory):
    with db_factory() as db:
        return [
            (row.event, row.user_id)
            for row in db.scalars(
                select(AuditLog).order_by(AuditLog.id)
            ).all()
        ]


def test_member_is_forbidden(client, holder, users):
    holder["user"] = users["bob"]
    assert client.get("/api/admin/allowlist").status_code == 403
    resp = client.post(
        "/api/admin/allowlist", json={"email": "new@example.com"}
    )
    assert resp.status_code == 403
    resp = client.delete("/api/admin/allowlist/new@example.com")
    assert resp.status_code == 403


def test_list_allowlist_empty_then_seeded(client, db_factory, users):
    assert client.get("/api/admin/allowlist").json() == []
    with db_factory() as db:
        db.add(
            AllowlistEntry(
                email="seed@example.com", added_by=users["alice"].id
            )
        )
        db.commit()
    body = client.get("/api/admin/allowlist").json()
    assert len(body) == 1
    assert body[0]["email"] == "seed@example.com"
    assert body[0]["added_by"] == str(users["alice"].id)
    assert body[0]["created_at"] is not None


def test_add_to_allowlist(client, db_factory, users):
    resp = client.post(
        "/api/admin/allowlist", json={"email": "  New@Example.com "}
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "New@Example.com"
    assert body["added_by"] == str(users["alice"].id)
    assert _audit_events(db_factory) == [
        ("allowlist_added", users["alice"].id)
    ]
    emails = [
        row["email"] for row in client.get("/api/admin/allowlist").json()
    ]
    assert emails == ["New@Example.com"]


def test_add_duplicate_is_409_case_insensitive(client):
    client.post("/api/admin/allowlist", json={"email": "dup@example.com"})
    resp = client.post(
        "/api/admin/allowlist", json={"email": "DUP@example.com"}
    )
    assert resp.status_code == 409


def test_add_invalid_email_422(client):
    for bad in (None, "", "not-an-email", "a@b", "a b@c.com", 42):
        resp = client.post("/api/admin/allowlist", json={"email": bad})
        assert resp.status_code == 422, bad
        assert resp.json()["error"] == "validation_error"


def test_remove_from_allowlist(client, db_factory, users):
    client.post("/api/admin/allowlist", json={"email": "gone@example.com"})
    resp = client.delete("/api/admin/allowlist/gone@example.com")
    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == "gone@example.com"
    assert client.get("/api/admin/allowlist").json() == []
    assert _audit_events(db_factory) == [
        ("allowlist_added", users["alice"].id),
        ("allowlist_removed", users["alice"].id),
    ]


def test_remove_is_case_insensitive(client):
    client.post("/api/admin/allowlist", json={"email": "Case@Example.com"})
    resp = client.delete("/api/admin/allowlist/case@example.com")
    assert resp.status_code == 200


def test_remove_absent_is_404(client):
    resp = client.delete("/api/admin/allowlist/absent@example.com")
    assert resp.status_code == 404
    assert resp.json()["error"] == "not_found"


def test_add_csrf_required(client, holder):
    holder["csrf_ok"] = False
    resp = client.post(
        "/api/admin/allowlist", json={"email": "new@example.com"}
    )
    assert resp.status_code == 403
