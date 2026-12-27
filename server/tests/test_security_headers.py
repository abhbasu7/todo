"""Security headers must ride on every response class:
success, static, unauthenticated API errors, and redirects."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app, base_url="https://testserver")


def _assert_headers(resp):
    assert resp.headers["content-security-policy"].startswith("default-src 'self'")
    assert "script-src 'self'" in resp.headers["content-security-policy"]
    assert "unsafe-inline" not in resp.headers["content-security-policy"]
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert "max-age=" in resp.headers["strict-transport-security"]


def test_headers_on_healthz():
    _assert_headers(client.get("/healthz"))


def test_headers_on_static_root():
    _assert_headers(client.get("/"))


def test_headers_on_api_401():
    _assert_headers(client.get("/api/me"))


def test_headers_on_oauth_redirect():
    _assert_headers(client.get("/auth/google/login", follow_redirects=False))
