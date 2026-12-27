"""Tasks API tests (C2).

Drives auth through FastAPI dependency_overrides with fakes
(the real app.auth.deps is imported, per the Wave 2 brief) and
runs against a throwaway sqlite database; the models are
dialect-portable by design.
"""

import uuid
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.tasks import router
from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import Base, Project, Subtask, Task, User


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


@pytest.fixture()
def project_client(db_factory, holder):
    """A client that also mounts the projects router, for the
    fixtures that need to create projects through the API."""
    from app.api.projects import router as projects_router

    app = FastAPI()
    app.include_router(router)
    app.include_router(projects_router)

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


def _create(client, **overrides):
    payload = {"title": "Task"}
    payload.update(overrides)
    resp = client.post("/api/tasks", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- create + read ---


def test_create_task_defaults(client):
    body = _create(client)
    assert body["title"] == "Task"
    assert body["project_id"] is None
    assert body["notes"] is None
    assert body["due"] is None
    assert body["priority"] == "med"
    assert body["pinned"] is False
    assert body["pin_seq"] == 0
    assert body["urgent"] is False
    assert body["done"] is False
    assert body["done_at"] is None
    assert body["position"] == 0.0
    assert body["version"] == 1
    assert body["deleted_at"] is None
    uuid.UUID(body["id"])


def test_create_task_full_fields(project_client):
    pid = project_client.post(
        "/api/projects", json={"name": "Work"}
    ).json()["id"]
    body = _create(
        project_client,
        title="  Write spec  ",
        notes="some notes",
        due="2027-01-15",
        priority="high",
        project_id=pid,
        urgent=True,
    )
    assert body["title"] == "Write spec"  # stored stripped
    assert body["notes"] == "some notes"
    assert body["due"] == "2027-01-15"
    assert body["priority"] == "high"
    assert body["project_id"] == pid
    assert body["urgent"] is True


def test_create_task_position_sparse_per_group(project_client):
    pid = project_client.post(
        "/api/projects", json={"name": "Work"}
    ).json()["id"]
    a = _create(project_client, title="a", project_id=pid)
    b = _create(project_client, title="b", project_id=pid)
    inbox = _create(project_client, title="inbox")
    assert (a["position"], b["position"]) == (0.0, 1024.0)
    # Inbox is its own ordering group.
    assert inbox["position"] == 0.0


def test_create_task_validation(client):
    resp = client.post("/api/tasks", json={})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    resp = client.post("/api/tasks", json={"title": "   "})
    assert resp.status_code == 422

    resp = client.post("/api/tasks", json={"title": "x" * 501})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    resp = client.post("/api/tasks", json={"title": "x" * 500})
    assert resp.status_code == 201

    resp = client.post(
        "/api/tasks", json={"title": "t", "priority": "urgent"}
    )
    assert resp.status_code == 422

    resp = client.post(
        "/api/tasks", json={"title": "t", "due": "next Friday"}
    )
    assert resp.status_code == 422

    resp = client.post(
        "/api/tasks", json={"title": "t", "project_id": str(uuid.uuid4())}
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    resp = client.post(
        "/api/tasks", json={"title": "t", "pinned": "yes"}
    )
    assert resp.status_code == 422


def test_create_task_notes_cap(client):
    resp = client.post(
        "/api/tasks", json={"title": "t", "notes": "n" * (10 * 1024)}
    )
    assert resp.status_code == 201

    resp = client.post(
        "/api/tasks", json={"title": "t", "notes": "n" * (10 * 1024 + 1)}
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    # The cap is on bytes, not characters.
    resp = client.post(
        "/api/tasks", json={"title": "t", "notes": "é" * 5121}
    )
    assert resp.status_code == 422


def test_task_quota_counts_trash(client, db_factory, users):
    alice = users["alice"]
    now = datetime.now(timezone.utc)
    rows = [
        {
            "id": uuid.uuid4(),
            "user_id": alice.id,
            "title": f"t{i}",
            "priority": "med",
            "pinned": False,
            "pin_seq": 0,
            "urgent": False,
            "done": False,
            "position": float(i),
            "version": 1,
            "created_at": now,
            "updated_at": now,
            # Half of them already in the Trash: the quota
            # counts live + trashed (DES-22).
            "deleted_at": now if i % 2 else None,
        }
        for i in range(10_000)
    ]
    with db_factory() as db:
        db.execute(insert(Task), rows)
        db.commit()
    resp = client.post("/api/tasks", json={"title": "one too many"})
    assert resp.status_code == 409
    assert resp.json()["error"] == "quota_exceeded"


def test_get_task_and_scoping(client, holder, users):
    body = _create(client)
    resp = client.get(f"/api/tasks/{body['id']}")
    assert resp.status_code == 200
    assert resp.json()["id"] == body["id"]

    holder["user"] = users["bob"]
    resp = client.get(f"/api/tasks/{body['id']}")
    assert resp.status_code == 404
    assert resp.json()["error"] == "not_found"

    resp = client.get(f"/api/tasks/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_list_tasks_filters_and_pagination(project_client):
    pid = project_client.post(
        "/api/projects", json={"name": "Work"}
    ).json()["id"]
    _create(project_client, title="inbox-1")
    _create(project_client, title="work-1", project_id=pid)
    _create(project_client, title="work-2", project_id=pid)

    titles = [t["title"] for t in project_client.get("/api/tasks").json()]
    assert titles == ["inbox-1", "work-1", "work-2"]

    resp = project_client.get(
        "/api/tasks", params={"project_id": pid}
    )
    assert [t["title"] for t in resp.json()] == ["work-1", "work-2"]

    resp = project_client.get(
        "/api/tasks", params={"limit": 2, "offset": 2}
    )
    assert [t["title"] for t in resp.json()] == ["work-2"]

    resp = project_client.get("/api/tasks", params={"limit": 9999})
    assert resp.status_code == 200
    assert len(resp.json()) == 3


# --- PATCH: versioning, fields, pin_seq, done ---


def test_patch_round_trip_and_version_flow(client):
    body = _create(client)
    tid = body["id"]

    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 1, "title": "Renamed"}
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Renamed"
    assert resp.json()["version"] == 2

    # Replaying the stale base version conflicts, and the body
    # carries the current row.
    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 1, "title": "Stale"}
    )
    assert resp.status_code == 409
    body409 = resp.json()
    assert body409["error"] == "version_conflict"
    assert body409["task"]["version"] == 2
    assert body409["task"]["title"] == "Renamed"

    # Re-applying on top of the current version succeeds.
    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 2, "title": "Stale"}
    )
    assert resp.status_code == 200
    assert resp.json()["version"] == 3

    # version is required and must be an integer.
    resp = client.patch(f"/api/tasks/{tid}", json={"title": "No ver"})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"
    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": "3", "title": "Bad ver"}
    )
    assert resp.status_code == 422


def test_patch_field_validation(client):
    body = _create(client)
    tid = body["id"]

    def patch(**fields):
        payload = {"version": body["version"]}
        payload.update(fields)
        return client.patch(f"/api/tasks/{tid}", json=payload)

    assert patch(title="x" * 501).status_code == 422
    assert patch(notes="n" * (10 * 1024 + 1)).status_code == 422
    assert patch(priority="max").status_code == 422
    assert patch(due="2027-13-01").status_code == 422
    assert patch(project_id=str(uuid.uuid4())).status_code == 422
    assert patch(done="yes").status_code == 422

    resp = patch(notes=None, due=None, priority="low")
    assert resp.status_code == 200
    assert resp.json()["priority"] == "low"


def test_patch_scoping_and_trashed(client, holder, users):
    body = _create(client)
    tid = body["id"]

    holder["user"] = users["bob"]
    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 1, "title": "Stolen"}
    )
    assert resp.status_code == 404

    holder["user"] = users["alice"]
    assert client.delete(f"/api/tasks/{tid}").status_code == 200
    # A trashed task is not editable; restore is the path back.
    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 1, "title": "Zombie"}
    )
    assert resp.status_code == 404


def test_patch_move_between_projects(project_client):
    pid = project_client.post(
        "/api/projects", json={"name": "Work"}
    ).json()["id"]
    body = _create(project_client)
    resp = project_client.patch(
        f"/api/tasks/{body['id']}",
        json={"version": 1, "project_id": pid},
    )
    assert resp.status_code == 200
    assert resp.json()["project_id"] == pid

    resp = project_client.patch(
        f"/api/tasks/{body['id']}",
        json={"version": 2, "project_id": None},
    )
    assert resp.status_code == 200
    assert resp.json()["project_id"] is None


def test_pin_seq_lifecycle(client):
    a = _create(client, title="a")
    b = _create(client, title="b")

    resp = client.patch(
        f"/api/tasks/{a['id']}", json={"version": 1, "pinned": True}
    )
    assert resp.json()["pinned"] is True
    assert resp.json()["pin_seq"] == 1

    resp = client.patch(
        f"/api/tasks/{b['id']}", json={"version": 1, "pinned": True}
    )
    # Most recently pinned goes on top of the pinned group.
    assert resp.json()["pin_seq"] == 2

    # Re-asserting pinned on an already pinned task keeps seq.
    resp = client.patch(
        f"/api/tasks/{a['id']}", json={"version": 2, "pinned": True}
    )
    assert resp.json()["pin_seq"] == 1

    # Unpinning clears the sequence.
    resp = client.patch(
        f"/api/tasks/{a['id']}", json={"version": 3, "pinned": False}
    )
    assert resp.json()["pinned"] is False
    assert resp.json()["pin_seq"] == 0

    # Creating already-pinned takes the next sequence.
    c = _create(client, title="c", pinned=True)
    assert c["pin_seq"] == 3


def test_done_sets_and_clears_done_at(client):
    body = _create(client)
    tid = body["id"]

    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 1, "done": True}
    )
    assert resp.json()["done"] is True
    assert resp.json()["done_at"] is not None
    done_at = resp.json()["done_at"]

    # Staying done does not move done_at.
    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 2, "done": True}
    )
    assert resp.json()["done_at"] == done_at

    resp = client.patch(
        f"/api/tasks/{tid}", json={"version": 3, "done": False}
    )
    assert resp.json()["done"] is False
    assert resp.json()["done_at"] is None

    created_done = _create(client, title="pre-done", done=True)
    assert created_done["done_at"] is not None


# --- trash / restore / permanent ---


def test_trash_restore_permanent_flow(client, db_factory):
    body = _create(client)
    tid = body["id"]

    resp = client.delete(f"/api/tasks/{tid}")
    assert resp.status_code == 200
    assert resp.json()["deleted_at"] is not None

    # Out of the live list, into the Trash list; GET still works.
    assert client.get("/api/tasks").json() == []
    trash = client.get("/api/tasks", params={"trash": 1}).json()
    assert [t["id"] for t in trash] == [tid]
    assert client.get(f"/api/tasks/{tid}").status_code == 200

    # A second soft delete is a 404.
    assert client.delete(f"/api/tasks/{tid}").status_code == 404

    resp = client.post(f"/api/tasks/{tid}/restore")
    assert resp.status_code == 200
    assert resp.json()["deleted_at"] is None
    assert [t["id"] for t in client.get("/api/tasks").json()] == [tid]

    # Permanent delete is Trash-only.
    resp = client.delete(f"/api/tasks/{tid}/permanent")
    assert resp.status_code == 404

    assert client.delete(f"/api/tasks/{tid}").status_code == 200
    resp = client.delete(f"/api/tasks/{tid}/permanent")
    assert resp.status_code == 200
    assert resp.json()["id"] == tid
    assert client.get(f"/api/tasks/{tid}").status_code == 404
    assert client.get("/api/tasks", params={"trash": 1}).json() == []

    with db_factory() as db:
        assert db.get(Task, uuid.UUID(tid)) is None


def test_restore_live_task_is_404(client):
    body = _create(client)
    resp = client.post(f"/api/tasks/{body['id']}/restore")
    assert resp.status_code == 404
    assert resp.json()["error"] == "not_found"


def test_permanent_delete_removes_subtasks(client, db_factory, users):
    body = _create(client)
    tid = uuid.UUID(body["id"])
    with db_factory() as db:
        db.add(
            Subtask(
                task_id=tid,
                user_id=users["alice"].id,
                title="child",
            )
        )
        db.commit()

    assert client.delete(f"/api/tasks/{tid}").status_code == 200
    assert client.delete(f"/api/tasks/{tid}/permanent").status_code == 200

    with db_factory() as db:
        remaining = db.scalars(
            select(Subtask).where(Subtask.task_id == tid)
        ).all()
        assert remaining == []


def test_restored_task_keeps_inbox_after_project_delete(project_client):
    pid = project_client.post(
        "/api/projects", json={"name": "Work"}
    ).json()["id"]
    body = _create(project_client, project_id=pid)
    tid = body["id"]

    assert project_client.delete(f"/api/tasks/{tid}").status_code == 200
    assert project_client.delete(f"/api/projects/{pid}").status_code == 200

    resp = project_client.post(f"/api/tasks/{tid}/restore")
    assert resp.status_code == 200
    # The C1 ruling rehomed the trashed task at project-delete
    # time, so the restore lands in Inbox.
    assert resp.json()["project_id"] is None


# --- reorder ---


def test_reorder_rewrites_positions(client):
    a = _create(client, title="a")
    b = _create(client, title="b")
    c = _create(client, title="c")

    resp = client.post(
        "/api/tasks/reorder",
        json={"ids": [c["id"], a["id"], b["id"]]},
    )
    assert resp.status_code == 200
    rows = resp.json()
    assert [t["title"] for t in rows] == ["c", "a", "b"]
    assert [t["position"] for t in rows] == [1024.0, 2048.0, 3072.0]

    titles = [t["title"] for t in client.get("/api/tasks").json()]
    assert titles == ["c", "a", "b"]


def test_reorder_is_atomic_on_bad_input(client, holder, users):
    a = _create(client, title="a")
    b = _create(client, title="b")
    before = {t["id"]: t["position"] for t in client.get("/api/tasks").json()}

    # A foreign id in the list rejects the whole reorder.
    holder["user"] = users["bob"]
    foreign = _create(client, title="bob's")
    holder["user"] = users["alice"]
    resp = client.post(
        "/api/tasks/reorder",
        json={"ids": [b["id"], foreign["id"], a["id"]]},
    )
    assert resp.status_code == 404

    # A missing id likewise.
    resp = client.post(
        "/api/tasks/reorder",
        json={"ids": [b["id"], str(uuid.uuid4())]},
    )
    assert resp.status_code == 404

    after = {t["id"]: t["position"] for t in client.get("/api/tasks").json()}
    assert after == before


def test_reorder_validation(project_client):
    pid = project_client.post(
        "/api/projects", json={"name": "Work"}
    ).json()["id"]
    inbox = _create(project_client, title="inbox")
    in_project = _create(project_client, title="work", project_id=pid)

    # Spanning two ordering groups is rejected.
    resp = project_client.post(
        "/api/tasks/reorder",
        json={"ids": [inbox["id"], in_project["id"]]},
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"

    resp = project_client.post("/api/tasks/reorder", json={"ids": []})
    assert resp.status_code == 422

    resp = project_client.post(
        "/api/tasks/reorder", json={"ids": [inbox["id"], inbox["id"]]}
    )
    assert resp.status_code == 422

    resp = project_client.post(
        "/api/tasks/reorder", json={"ids": ["not-a-uuid"]}
    )
    assert resp.status_code == 422

    # A trashed task cannot be reordered.
    assert (
        project_client.delete(f"/api/tasks/{inbox['id']}").status_code
        == 200
    )
    resp = project_client.post(
        "/api/tasks/reorder", json={"ids": [inbox["id"]]}
    )
    assert resp.status_code == 404


# --- auth wiring ---


def test_mutations_require_csrf_gets_do_not(client, holder):
    body = _create(client)
    holder["csrf_ok"] = False
    assert client.get("/api/tasks").status_code == 200
    assert client.get(f"/api/tasks/{body['id']}").status_code == 200
    assert client.post("/api/tasks", json={"title": "x"}).status_code == 403
    assert (
        client.patch(
            f"/api/tasks/{body['id']}", json={"version": 1}
        ).status_code
        == 403
    )
    assert client.delete(f"/api/tasks/{body['id']}").status_code == 403
    assert (
        client.post(f"/api/tasks/{body['id']}/restore").status_code == 403
    )
    assert (
        client.delete(f"/api/tasks/{body['id']}/permanent").status_code
        == 403
    )
    assert (
        client.post(
            "/api/tasks/reorder", json={"ids": [body["id"]]}
        ).status_code
        == 403
    )


def test_unauthenticated_rejected(client, holder):
    holder["auth_ok"] = False
    assert client.get("/api/tasks").status_code == 401
    assert client.post("/api/tasks", json={"title": "x"}).status_code == 401
