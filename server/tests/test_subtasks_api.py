"""Subtasks API tests (C3).

Same harness as the tasks API tests: dependency_overrides
fakes for require_user / require_csrf against a throwaway
sqlite database.
"""

import uuid

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.subtasks import router as subtasks_router
from app.api.tasks import router as tasks_router
from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import Base, Subtask, Task, User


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
    app.include_router(tasks_router)
    app.include_router(subtasks_router)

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


def _task(client, **overrides):
    payload = {"title": "Parent"}
    payload.update(overrides)
    resp = client.post("/api/tasks", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _subtask(client, task_id, **overrides):
    payload = {"title": "Sub"}
    payload.update(overrides)
    resp = client.post(f"/api/tasks/{task_id}/subtasks", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- create ---


def test_create_subtask_defaults(client):
    task = _task(client)
    body = _subtask(client, task["id"])
    assert body["title"] == "Sub"
    assert body["task_id"] == task["id"]
    assert body["done"] is False
    assert body["priority"] == "med"
    assert body["position"] == 0.0
    uuid.UUID(body["id"])


def test_create_subtask_sparse_positions(client):
    task = _task(client)
    first = _subtask(client, task["id"], title="one")
    second = _subtask(client, task["id"], title="two")
    assert first["position"] == 0.0
    assert second["position"] == 1024.0


def test_create_subtask_explicit_fields(client):
    task = _task(client)
    body = _subtask(
        client, task["id"], title="  Trim me  ", priority="high",
        position=42.5,
    )
    assert body["title"] == "Trim me"
    assert body["priority"] == "high"
    assert body["position"] == 42.5


def test_create_subtask_validation(client):
    task = _task(client)
    resp = client.post(f"/api/tasks/{task['id']}/subtasks", json={})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"
    resp = client.post(
        f"/api/tasks/{task['id']}/subtasks", json={"title": "x" * 501}
    )
    assert resp.status_code == 422
    resp = client.post(
        f"/api/tasks/{task['id']}/subtasks",
        json={"title": "ok", "priority": "urgent"},
    )
    assert resp.status_code == 422


def test_create_subtask_missing_task_404(client):
    resp = client.post(
        f"/api/tasks/{uuid.uuid4()}/subtasks", json={"title": "Sub"}
    )
    assert resp.status_code == 404
    assert resp.json()["error"] == "not_found"


def test_create_subtask_other_users_task_404(client, holder, users):
    task = _task(client)
    holder["user"] = users["bob"]
    resp = client.post(
        f"/api/tasks/{task['id']}/subtasks", json={"title": "Sub"}
    )
    assert resp.status_code == 404


def test_create_subtask_trashed_task_404(client):
    task = _task(client)
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 200
    resp = client.post(
        f"/api/tasks/{task['id']}/subtasks", json={"title": "Sub"}
    )
    assert resp.status_code == 404


def test_create_subtask_csrf_required(client, holder):
    task = _task(client)
    holder["csrf_ok"] = False
    resp = client.post(
        f"/api/tasks/{task['id']}/subtasks", json={"title": "Sub"}
    )
    assert resp.status_code == 403


# --- patch ---


def test_patch_subtask(client):
    task = _task(client)
    sub = _subtask(client, task["id"])
    resp = client.patch(
        f"/api/subtasks/{sub['id']}",
        json={"title": "Renamed", "done": True, "priority": "low"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["title"] == "Renamed"
    assert body["done"] is True
    assert body["priority"] == "low"
    resp = client.patch(
        f"/api/subtasks/{sub['id']}", json={"done": False}
    )
    assert resp.json()["done"] is False


def test_patch_subtask_validation(client):
    task = _task(client)
    sub = _subtask(client, task["id"])
    resp = client.patch(
        f"/api/subtasks/{sub['id']}", json={"done": "yes"}
    )
    assert resp.status_code == 422
    resp = client.patch(
        f"/api/subtasks/{sub['id']}", json={"priority": "max"}
    )
    assert resp.status_code == 422


def test_patch_subtask_other_users_404(client, holder, users):
    task = _task(client)
    sub = _subtask(client, task["id"])
    holder["user"] = users["bob"]
    resp = client.patch(
        f"/api/subtasks/{sub['id']}", json={"done": True}
    )
    assert resp.status_code == 404


def test_patch_subtask_of_trashed_task_404(client):
    task = _task(client)
    sub = _subtask(client, task["id"])
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 200
    resp = client.patch(
        f"/api/subtasks/{sub['id']}", json={"done": True}
    )
    assert resp.status_code == 404


# --- delete ---


def test_delete_subtask_hard_delete(client, db_factory):
    task = _task(client)
    sub = _subtask(client, task["id"])
    resp = client.delete(f"/api/subtasks/{sub['id']}")
    assert resp.status_code == 200
    assert resp.json()["id"] == sub["id"]
    with db_factory() as db:
        gone = db.scalar(
            select(Subtask).where(Subtask.id == uuid.UUID(sub["id"]))
        )
        assert gone is None
    resp = client.delete(f"/api/subtasks/{sub['id']}")
    assert resp.status_code == 404


def test_delete_subtask_other_users_404(client, holder, users):
    task = _task(client)
    sub = _subtask(client, task["id"])
    holder["user"] = users["bob"]
    resp = client.delete(f"/api/subtasks/{sub['id']}")
    assert resp.status_code == 404


# --- reorder ---


def test_reorder_subtasks(client):
    task = _task(client)
    a = _subtask(client, task["id"], title="a")
    b = _subtask(client, task["id"], title="b")
    c = _subtask(client, task["id"], title="c")
    resp = client.post(
        "/api/subtasks/reorder",
        json={
            "task_id": task["id"],
            "ids": [c["id"], a["id"], b["id"]],
            # Redundant key the frontend also sends; ignored.
            "subtask_ids": [a["id"]],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [row["id"] for row in body] == [c["id"], a["id"], b["id"]]
    assert [row["position"] for row in body] == [1024.0, 2048.0, 3072.0]


def test_reorder_rejects_foreign_subtask_atomically(client, db_factory):
    task = _task(client)
    other_task = _task(client, title="Other parent")
    a = _subtask(client, task["id"], title="a")
    b = _subtask(client, task["id"], title="b")
    foreign = _subtask(client, other_task["id"], title="foreign")
    resp = client.post(
        "/api/subtasks/reorder",
        json={"task_id": task["id"], "ids": [b["id"], foreign["id"]]},
    )
    assert resp.status_code == 404
    with db_factory() as db:
        rows = {
            str(s.id): s.position
            for s in db.scalars(
                select(Subtask).where(Subtask.task_id == uuid.UUID(task["id"]))
            ).all()
        }
    assert rows[a["id"]] == 0.0
    assert rows[b["id"]] == 1024.0


def test_reorder_validation(client):
    task = _task(client)
    a = _subtask(client, task["id"])
    resp = client.post(
        "/api/subtasks/reorder", json={"ids": [a["id"]]}
    )
    assert resp.status_code == 422  # task_id missing
    resp = client.post(
        "/api/subtasks/reorder",
        json={"task_id": task["id"], "ids": []},
    )
    assert resp.status_code == 422  # empty list
    resp = client.post(
        "/api/subtasks/reorder",
        json={"task_id": task["id"], "ids": [a["id"], a["id"]]},
    )
    assert resp.status_code == 422  # duplicates
    resp = client.post(
        "/api/subtasks/reorder",
        json={"task_id": str(uuid.uuid4()), "ids": [a["id"]]},
    )
    assert resp.status_code == 404  # unknown task


def test_reorder_trashed_task_404(client):
    task = _task(client)
    a = _subtask(client, task["id"])
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 200
    resp = client.post(
        "/api/subtasks/reorder",
        json={"task_id": task["id"], "ids": [a["id"]]},
    )
    assert resp.status_code == 404
