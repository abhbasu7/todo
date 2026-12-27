"""Projects API tests (C1).

The auth workstream's app.auth.deps module is not on this
branch; when it is absent we install an in-memory stub so the
router can be imported, and every test drives auth through
FastAPI dependency_overrides with fakes. The database is a
throwaway sqlite database (Postgres is unavailable in this
environment); the models are dialect-portable by design.
"""

import sys
import types
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

try:
    from app.auth.deps import require_csrf, require_user
except ImportError:
    stub = types.ModuleType("app.auth.deps")

    def require_user():  # pragma: no cover - placeholder
        raise HTTPException(status_code=401, detail="not authenticated")

    def require_csrf():  # pragma: no cover - placeholder
        raise HTTPException(status_code=403, detail="csrf check failed")

    stub.require_user = require_user
    stub.require_csrf = require_csrf
    sys.modules["app.auth.deps"] = stub
    import app.auth

    app.auth.deps = stub

from app.api.projects import router  # noqa: E402
from app.db import get_db  # noqa: E402
from app.models import Base, Project, Task, User  # noqa: E402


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
    return {"user": users["alice"], "csrf_ok": True, "auth_ok": True}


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

    def fake_user():
        if not holder["auth_ok"]:
            raise HTTPException(status_code=401, detail="not authenticated")
        return holder["user"]

    def fake_csrf():
        if not holder["csrf_ok"]:
            raise HTTPException(status_code=403, detail="csrf check failed")
        return None

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_user] = fake_user
    app.dependency_overrides[require_csrf] = fake_csrf
    return TestClient(app)


def test_create_project(client, holder, users):
    resp = client.post("/api/projects", json={"name": "Errands"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Errands"
    assert body["position"] == 0.0
    assert body["deleted_at"] is None
    uuid.UUID(body["id"])  # parses as a uuid

    # Second project appends after the first (sparse positions).
    resp = client.post("/api/projects", json={"name": "Home"})
    assert resp.status_code == 201
    assert resp.json()["position"] == 1024.0


def test_create_project_name_validation(client):
    resp = client.post("/api/projects", json={})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    resp = client.post("/api/projects", json={"name": "   "})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    resp = client.post("/api/projects", json={"name": "x" * 201})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    resp = client.post("/api/projects", json={"name": "x" * 200})
    assert resp.status_code == 201


def test_create_project_explicit_position(client):
    resp = client.post(
        "/api/projects", json={"name": "Pinned", "position": 42.5}
    )
    assert resp.status_code == 201
    assert resp.json()["position"] == 42.5

    resp = client.post(
        "/api/projects", json={"name": "Bad", "position": "soon"}
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"


def test_list_projects_scoped_and_paginated(client, holder, users):
    for name in ["A", "B", "C"]:
        assert (
            client.post("/api/projects", json={"name": name}).status_code
            == 201
        )
    holder["user"] = users["bob"]
    assert (
        client.post("/api/projects", json={"name": "Bob's"}).status_code
        == 201
    )

    holder["user"] = users["alice"]
    resp = client.get("/api/projects")
    assert resp.status_code == 200
    assert [p["name"] for p in resp.json()] == ["A", "B", "C"]

    resp = client.get("/api/projects", params={"limit": 2, "offset": 1})
    assert [p["name"] for p in resp.json()] == ["B", "C"]

    # limit is clamped to the 500 max, not an error
    resp = client.get("/api/projects", params={"limit": 9999})
    assert resp.status_code == 200
    assert len(resp.json()) == 3

    holder["user"] = users["bob"]
    resp = client.get("/api/projects")
    assert [p["name"] for p in resp.json()] == ["Bob's"]


def test_update_project(client, holder, users):
    pid = client.post("/api/projects", json={"name": "Old"}).json()["id"]

    resp = client.patch(f"/api/projects/{pid}", json={"name": "New"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "New"

    resp = client.patch(
        f"/api/projects/{pid}", json={"position": 7.25}
    )
    assert resp.status_code == 200
    assert resp.json()["position"] == 7.25

    resp = client.patch(f"/api/projects/{pid}", json={"name": ""})
    assert resp.status_code == 422

    # Another user's project is invisible -> 404.
    holder["user"] = users["bob"]
    resp = client.patch(f"/api/projects/{pid}", json={"name": "Stolen"})
    assert resp.status_code == 404
    assert resp.json()["error"] == "not_found"

    resp = client.patch(
        f"/api/projects/{uuid.uuid4()}", json={"name": "Ghost"}
    )
    assert resp.status_code == 404


def test_delete_project_rehomes_all_tasks(client, db_factory, users):
    pid = client.post("/api/projects", json={"name": "Doomed"}).json()["id"]
    alice = users["alice"]
    now = datetime.now(timezone.utc)
    with db_factory() as db:
        live = Task(user_id=alice.id, project_id=uuid.UUID(pid), title="live")
        trashed = Task(
            user_id=alice.id,
            project_id=uuid.UUID(pid),
            title="trashed",
            deleted_at=now,
        )
        db.add_all([live, trashed])
        db.commit()
        live_id, trashed_id = live.id, trashed.id

    resp = client.delete(f"/api/projects/{pid}")
    assert resp.status_code == 200
    assert resp.json()["deleted_at"] is not None

    # Gone from the list; a second delete is a 404.
    assert client.get("/api/projects").json() == []
    assert client.delete(f"/api/projects/{pid}").status_code == 404

    with db_factory() as db:
        project = db.get(Project, uuid.UUID(pid))
        assert project.deleted_at is not None
        live = db.get(Task, live_id)
        trashed = db.get(Task, trashed_id)
        assert live.project_id is None  # rehomed to Inbox
        # Coordinator ruling (Wave 2): trashed tasks are
        # rehomed too — project_id nulled, deleted_at kept, so
        # restoring one lands it in Inbox.
        assert trashed.project_id is None
        assert trashed.deleted_at is not None
        assert trashed.deleted_at.replace(tzinfo=None) == now.replace(
            tzinfo=None
        )


def test_project_quota(client, db_factory, users):
    alice = users["alice"]
    with db_factory() as db:
        db.add_all(
            Project(user_id=alice.id, name=f"P{i}", position=float(i))
            for i in range(200)
        )
        db.commit()
    resp = client.post("/api/projects", json={"name": "One too many"})
    assert resp.status_code == 409
    assert resp.json()["error"] == "quota_exceeded"


def test_mutations_require_csrf_get_does_not(client, holder):
    holder["csrf_ok"] = False
    assert client.get("/api/projects").status_code == 200
    assert (
        client.post("/api/projects", json={"name": "X"}).status_code == 403
    )
    pid = uuid.uuid4()
    assert (
        client.patch(f"/api/projects/{pid}", json={"name": "Y"}).status_code
        == 403
    )
    assert client.delete(f"/api/projects/{pid}").status_code == 403


def test_unauthenticated_rejected(client, holder):
    holder["auth_ok"] = False
    assert client.get("/api/projects").status_code == 401
    assert (
        client.post("/api/projects", json={"name": "X"}).status_code == 401
    )


def test_projects_ordered_by_position(client):
    client.post("/api/projects", json={"name": "second", "position": 20})
    client.post("/api/projects", json={"name": "first", "position": 10})
    names = [p["name"] for p in client.get("/api/projects").json()]
    assert names == ["first", "second"]
