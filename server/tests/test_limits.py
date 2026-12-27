"""Limits tests (C5, DES-22 "Limits").

Builds small FastAPI apps wrapped directly in LimitsMiddleware
with shrunken thresholds and a fake clock, so refill/reset and
lockout expiry are deterministic. The existing suites are
unaffected: they never install the middleware.
"""

import asyncio

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.testclient import TestClient

from app.limits import (
    LimitsMiddleware,
    body_limit_for,
    install_limits,
    register_body_limit,
)


class FakeClock:
    def __init__(self):
        self.t = 1_000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def _resolver_from_header(scope):
    for key, value in scope.get("headers", []):
        if key.lower() == b"x-test-user":
            return value.decode("latin-1")
    return None


def build_app(clock, **kwargs):
    kwargs.setdefault("user_resolver", _resolver_from_header)
    inner = FastAPI()

    @inner.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @inner.get("/api/tasks")
    def tasks():
        return []

    @inner.post("/api/echo")
    async def echo(request: Request):
        body = await request.body()
        return {"length": len(body)}

    @inner.post("/api/import")
    async def import_(request: Request):
        body = await request.body()
        return {"length": len(body)}

    @inner.get("/auth/google/login")
    def google_login():
        return {"ok": True}

    @inner.post("/auth/logout")
    def logout():
        return {"status": "ok"}

    @inner.get("/auth/google/callback")
    def google_callback(mode: str = "ok"):
        if mode == "bad_state":
            return JSONResponse({"error": "invalid_state"}, status_code=400)
        if mode == "bad_token":
            return JSONResponse(
                {"error": "invalid_id_token"}, status_code=401
            )
        if mode == "unverified":
            return JSONResponse(
                {"error": "email_not_verified"}, status_code=403
            )
        if mode == "denied":
            return RedirectResponse(
                "https://todowiz.nanoapp.cc/?error=not_invited",
                status_code=302,
            )
        if mode == "upstream":
            return JSONResponse(
                {"error": "token_exchange_failed"}, status_code=502
            )
        return RedirectResponse("/", status_code=302)

    app = LimitsMiddleware(inner, now=clock, **kwargs)
    return TestClient(app, base_url="https://testserver")


@pytest.fixture()
def clock():
    return FakeClock()


# -- API rate limit -------------------------------------------------------


def test_api_limit_trips_at_threshold_and_recovers(clock):
    client = build_app(clock, api_limit=3, api_window=60.0)
    for _ in range(3):
        assert client.get("/api/tasks").status_code == 200
    resp = client.get("/api/tasks")
    assert resp.status_code == 429
    assert resp.json()["error"] == "rate_limited"
    assert int(resp.headers["Retry-After"]) >= 1
    clock.advance(60.0)
    assert client.get("/api/tasks").status_code == 200


def test_api_limit_is_per_user_with_ip_fallback(clock):
    client = build_app(clock, api_limit=2, api_window=60.0)
    alice = {"X-Test-User": "alice"}
    bob = {"X-Test-User": "bob"}
    assert client.get("/api/tasks", headers=alice).status_code == 200
    assert client.get("/api/tasks", headers=alice).status_code == 200
    assert client.get("/api/tasks", headers=alice).status_code == 429
    # A different user has her own bucket...
    assert client.get("/api/tasks", headers=bob).status_code == 200
    # ...and so does the unauthenticated IP bucket.
    assert client.get("/api/tasks").status_code == 200
    assert client.get("/api/tasks").status_code == 200
    assert client.get("/api/tasks").status_code == 429


def test_auth_bucket_is_separate_and_smaller(clock):
    client = build_app(
        clock, api_limit=100, auth_limit=2, auth_window=60.0
    )
    assert client.get("/auth/google/login").status_code == 200
    assert client.get("/auth/google/login").status_code == 200
    resp = client.get("/auth/google/login")
    assert resp.status_code == 429
    assert resp.json()["error"] == "rate_limited"
    assert "Retry-After" in resp.headers
    # The API bucket is untouched by auth traffic.
    assert client.get("/api/tasks").status_code == 200


def test_unlimited_paths_are_not_limited(clock):
    client = build_app(clock, api_limit=1, auth_limit=1)
    for _ in range(5):
        assert client.get("/healthz").status_code == 200


# -- body cap -------------------------------------------------------------


def test_body_cap_rejects_oversized_with_413_flat_shape(clock):
    client = build_app(clock, body_limit=16)
    resp = client.post("/api/echo", content=b"x" * 17)
    assert resp.status_code == 413
    assert resp.json()["error"] == "payload_too_large"
    assert client.post("/api/echo", content=b"x" * 16).status_code == 200


def test_body_cap_override_for_import(clock):
    register_body_limit("POST", "/api/import", 1024)
    try:
        client = build_app(clock, body_limit=16)
        resp = client.post("/api/import", content=b"x" * 100)
        assert resp.status_code == 200
        assert resp.json() == {"length": 100}
        # The same body elsewhere is still capped.
        assert client.post("/api/echo", content=b"x" * 100).status_code == 413
        assert body_limit_for("POST", "/api/import", 16) == 1024
    finally:
        from app import limits

        limits._body_overrides.pop(("POST", "/api/import"), None)


def test_body_cap_counts_streamed_body_without_content_length(clock):
    inner = FastAPI()

    @inner.post("/api/echo")
    async def echo(request: Request):
        return {"length": len(await request.body())}

    app = LimitsMiddleware(inner, body_limit=16, now=clock)
    messages = [
        {"type": "http.request", "body": b"x" * 10, "more_body": True},
        {"type": "http.request", "body": b"x" * 10, "more_body": False},
    ]
    sent = []

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/echo",
        "headers": [],
        "client": ("203.0.113.7", 12345),
        "query_string": b"",
    }
    asyncio.run(app(scope, receive, send))
    starts = [m for m in sent if m["type"] == "http.response.start"]
    assert starts and starts[0]["status"] == 413


# -- auth lockout -----------------------------------------------------------


def _fail(client, mode, times=1):
    for _ in range(times):
        resp = client.get(
            "/auth/google/callback",
            params={"mode": mode},
            follow_redirects=False,
        )
        assert resp.status_code in (302, 400, 401, 403)


def _locked(client):
    return client.get("/auth/google/login").status_code == 429


def test_lockout_engages_after_5_failures_and_expires(clock):
    client = build_app(clock, auth_limit=1000, lockout_threshold=5,
                       lockout_seconds=900)
    _fail(client, "unverified", times=4)
    assert not _locked(client)
    _fail(client, "unverified")
    assert _locked(client)
    resp = client.get("/auth/google/login")
    assert resp.json()["error"] == "rate_limited"
    assert int(resp.headers["Retry-After"]) > 0
    clock.advance(899)
    assert _locked(client)
    clock.advance(2)
    assert not _locked(client)


def test_lockout_counts_each_failure_class(clock):
    client = build_app(clock, auth_limit=1000)
    _fail(client, "bad_state", times=2)      # bad callback (400)
    _fail(client, "bad_token")               # bad callback (401)
    _fail(client, "unverified")              # unverified email (403)
    _fail(client, "denied")                  # allowlist denial (302)
    assert _locked(client)


def test_lockout_success_resets_consecutive_counter(clock):
    client = build_app(clock, auth_limit=1000)
    _fail(client, "unverified", times=4)
    ok = client.get(
        "/auth/google/callback",
        params={"mode": "ok"},
        follow_redirects=False,
    )
    assert ok.status_code == 302
    _fail(client, "unverified", times=4)
    assert not _locked(client)
    _fail(client, "unverified")
    assert _locked(client)


def test_lockout_ignores_upstream_502s(clock):
    client = build_app(clock, auth_limit=1000)
    for _ in range(6):
        resp = client.get(
            "/auth/google/callback",
            params={"mode": "upstream"},
            follow_redirects=False,
        )
        assert resp.status_code == 502
    assert not _locked(client)


def test_lockout_does_not_block_logout_or_api(clock):
    client = build_app(clock, auth_limit=1000, api_limit=100)
    _fail(client, "unverified", times=5)
    assert _locked(client)
    assert client.post("/auth/logout").status_code == 200
    assert client.get("/api/tasks").status_code == 200


# -- wiring -----------------------------------------------------------------


def test_install_limits_registers_middleware():
    app = FastAPI()

    @app.get("/api/tasks")
    def tasks():
        return []

    install_limits(app, api_limit=1, api_window=60.0)
    client = TestClient(app, base_url="https://testserver")
    assert client.get("/api/tasks").status_code == 200
    assert client.get("/api/tasks").status_code == 429
