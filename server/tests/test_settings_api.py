"""Settings API tests (C4).

Same harness as the tasks API tests: dependency_overrides
fakes for require_user / require_csrf against a throwaway
sqlite database.
"""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.settings import router
from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import Base, User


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


def test_get_settings_unset_returns_empty_object(client):
    resp = client.get("/api/settings")
    assert resp.status_code == 200
    assert resp.json() == {"settings": {}}


def test_put_get_round_trip(client):
    payload = {
        "dark": True,
        "viewMode": "today",
        "projectScope": "all",
        "listW": 320,
        "detailCollapsed": False,
        "controlsCollapsed": True,
        "disclaimerAcceptedAt": "2026-12-27T00:00:00Z",
    }
    resp = client.put("/api/settings", json=payload)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"settings": payload}
    resp = client.get("/api/settings")
    assert resp.json() == {"settings": payload}


def test_put_replaces_not_merges(client):
    client.put("/api/settings", json={"dark": True, "listW": 320})
    resp = client.put("/api/settings", json={"dark": False})
    assert resp.json() == {"settings": {"dark": False}}
    assert client.get("/api/settings").json() == {
        "settings": {"dark": False}
    }


def test_settings_are_per_user(client, holder, users):
    client.put("/api/settings", json={"dark": True})
    holder["user"] = users["bob"]
    assert client.get("/api/settings").json() == {"settings": {}}
    client.put("/api/settings", json={"dark": False})
    holder["user"] = users["alice"]
    assert client.get("/api/settings").json() == {
        "settings": {"dark": True}
    }


def test_put_settings_size_cap(client):
    resp = client.put("/api/settings", json={"blob": "x" * 11000})
    assert resp.status_code == 422
    assert resp.json()["error"] == "validation_error"


def test_put_settings_csrf_required(client, holder):
    holder["csrf_ok"] = False
    resp = client.put("/api/settings", json={"dark": True})
    assert resp.status_code == 403


def test_settings_require_auth(client, holder):
    holder["auth_ok"] = False
    assert client.get("/api/settings").status_code == 401
    assert client.put("/api/settings", json={}).status_code == 401
