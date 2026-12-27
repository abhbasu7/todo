"""B3: GitHub OAuth — state + PKCE login redirect, code
exchange, primary + verified email selection, and the
hand-off to resolve_login."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from urllib.parse import parse_qs, urlparse

from app.auth import github

GH_ID = 424242
PROFILE = {"id": GH_ID, "login": "octo"}
GOOD_EMAILS = [
    {"email": "other@example.com", "primary": False, "verified": True},
    {"email": "user@example.com", "primary": True, "verified": True},
]


@pytest.fixture(autouse=True)
def gh_env(monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "test-gh-client-id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "test-gh-secret")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("BASE_URL", "https://todowiz.nanoapp.cc")


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(github.router)
    return TestClient(app, base_url="https://testserver")


def test_login_redirect_has_state_pkce_scope(client):
    resp = client.get("/auth/github/login", follow_redirects=False)
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith(github.AUTH_URL + "?")
    params = parse_qs(urlparse(location).query)
    assert params["client_id"] == ["test-gh-client-id"]
    assert params["scope"] == ["read:user user:email"]
    assert params["redirect_uri"] == [
        "https://todowiz.nanoapp.cc/auth/github/callback"
    ]
    assert params["code_challenge_method"] == ["S256"]
    assert params["state"] and params["code_challenge"]


def _start_flow(client):
    resp = client.get("/auth/github/login", follow_redirects=False)
    params = parse_qs(urlparse(resp.headers["location"]).query)
    return params["state"][0]


def _wire_callback(monkeypatch, emails=GOOD_EMAILS, profile=PROFILE,
                   resolve_result=None, resolve_exc=None):
    monkeypatch.setattr(
        github, "exchange_code",
        lambda code, verifier: {"access_token": "gh-token"},
    )
    monkeypatch.setattr(github, "fetch_user", lambda token: profile)
    monkeypatch.setattr(github, "fetch_emails", lambda token: emails)
    calls = []

    def fake_resolve(provider, subject, email, user_agent, ip):
        calls.append((provider, subject, email))
        if resolve_exc is not None:
            raise resolve_exc
        if resolve_result is not None:
            return resolve_result
        raise github.ResolutionNotImplemented("stub in tests")

    monkeypatch.setattr(github, "resolve_login", fake_resolve)
    return calls


def test_callback_success_sets_session_cookie(client, monkeypatch):
    state = _start_flow(client)
    calls = _wire_callback(
        monkeypatch,
        resolve_result={"user_id": "u-1", "token": "raw-session-token"},
    )
    resp = client.get(
        f"/auth/github/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == "/"
    # Subject is the GitHub user id, stringified.
    assert calls == [("github", str(GH_ID), "user@example.com")]
    set_cookie = resp.headers["set-cookie"]
    assert "todowiz_session=raw-session-token" in set_cookie
    assert "HttpOnly" in set_cookie and "Secure" in set_cookie
    assert "SameSite=lax" in set_cookie


def test_callback_not_invited_redirects_to_app(client, monkeypatch):
    state = _start_flow(client)
    calls = _wire_callback(
        monkeypatch,
        resolve_exc=github.AllowlistDenied("not on the allowlist"),
    )
    resp = client.get(
        f"/auth/github/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/?error=not_invited")
    assert calls == [("github", str(GH_ID), "user@example.com")]
    # No session is created for a denied sign-in.
    assert "todowiz_session" not in resp.headers.get("set-cookie", "")


def test_callback_no_primary_email_refused(client, monkeypatch):
    state = _start_flow(client)
    calls = _wire_callback(
        monkeypatch,
        emails=[{"email": "user@example.com", "primary": False,
                 "verified": True}],
        resolve_result={"user_id": "u-1", "token": "t"},
    )
    resp = client.get(
        f"/auth/github/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 403
    assert resp.json() == {"error": "no_verified_email"}
    assert calls == []  # resolution never reached


def test_callback_primary_but_unverified_refused(client, monkeypatch):
    state = _start_flow(client)
    calls = _wire_callback(
        monkeypatch,
        emails=[
            {"email": "user@example.com", "primary": True,
             "verified": False},
            {"email": "other@example.com", "primary": False,
             "verified": True},
        ],
        resolve_result={"user_id": "u-1", "token": "t"},
    )
    resp = client.get(
        f"/auth/github/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 403
    assert resp.json() == {"error": "no_verified_email"}
    assert calls == []


def test_callback_bad_state_rejected(client, monkeypatch):
    _start_flow(client)
    _wire_callback(monkeypatch)
    resp = client.get(
        "/auth/github/callback?code=abc&state=forged",
        follow_redirects=False,
    )
    assert resp.status_code == 400
    assert resp.json() == {"error": "invalid_state"}


def test_callback_provider_error_rejected(client):
    resp = client.get(
        "/auth/github/callback?error=access_denied",
        follow_redirects=False,
    )
    assert resp.status_code == 400
    assert resp.json() == {"error": "oauth_failed"}


def test_callback_exchange_failure_is_502(client, monkeypatch):
    state = _start_flow(client)

    def boom(code, verifier):
        raise RuntimeError("provider down")

    monkeypatch.setattr(github, "exchange_code", boom)
    resp = client.get(
        f"/auth/github/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 502
    assert resp.json() == {"error": "token_exchange_failed"}
