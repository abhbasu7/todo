"""B2: Google OIDC — PKCE login redirect, ID-token
verification (iss/aud/exp/signature/nonce), email_verified
gate, and the hand-off to resolve_login."""
import base64
import json
import time
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.auth import google

CLIENT_ID = "test-client-id"


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _int_b64u(n: int) -> str:
    return _b64u(n.to_bytes((n.bit_length() + 7) // 8, "big"))


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def jwks(signing_key):
    pub = signing_key.public_key().public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": "test-key-1",
                "n": _int_b64u(pub.n),
                "e": _int_b64u(pub.e),
            }
        ]
    }


def make_jwt(key, claims, kid="test-key-1"):
    header = {"alg": "RS256", "kid": kid, "typ": "JWT"}
    signing_input = (
        _b64u(json.dumps(header).encode())
        + "."
        + _b64u(json.dumps(claims).encode())
    )
    signature = key.sign(
        signing_input.encode("ascii"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return signing_input + "." + _b64u(signature)


def good_claims(nonce="nonce-1", **overrides):
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "google-sub-42",
        "email": "user@example.com",
        "email_verified": True,
        "iat": now,
        "exp": now + 3600,
        "nonce": nonce,
    }
    claims.update(overrides)
    return claims


def test_verify_good_token(signing_key, jwks):
    token = make_jwt(signing_key, good_claims())
    claims = google.verify_id_token(token, jwks, CLIENT_ID, "nonce-1")
    assert claims["sub"] == "google-sub-42"
    assert claims["email"] == "user@example.com"


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "https://evil.example.com"},
        {"aud": "some-other-client"},
        {"exp": int(time.time()) - 60},
        {"nonce": "not-the-nonce"},
    ],
)
def test_verify_rejects_bad_claims(signing_key, jwks, overrides):
    token = make_jwt(signing_key, good_claims(**overrides))
    with pytest.raises(google.OAuthRefused):
        google.verify_id_token(token, jwks, CLIENT_ID, "nonce-1")


def test_verify_rejects_wrong_key(jwks):
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = make_jwt(other_key, good_claims())
    with pytest.raises(google.OAuthRefused):
        google.verify_id_token(token, jwks, CLIENT_ID, "nonce-1")


def test_login_redirect_has_pkce_state_nonce(client):
    resp = client.get("/auth/google/login", follow_redirects=False)
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith(google.AUTH_URL + "?")
    params = parse_qs(urlparse(location).query)
    assert params["code_challenge_method"] == ["S256"]
    assert params["response_type"] == ["code"]
    assert params["scope"] == ["openid email profile"]
    assert params["redirect_uri"] == [
        "https://todowiz.nanoapp.cc/auth/google/callback"
    ]
    assert params["state"] and params["nonce"] and params["code_challenge"]


def _start_flow(client):
    resp = client.get("/auth/google/login", follow_redirects=False)
    params = parse_qs(urlparse(resp.headers["location"]).query)
    return params["state"][0], params["nonce"][0]


def _wire_callback(monkeypatch, signing_key, jwks, claims,
                   resolve_result=None, resolve_exc=None):
    token = make_jwt(signing_key, claims)
    monkeypatch.setattr(
        google, "exchange_code", lambda code, verifier: {"id_token": token}
    )
    monkeypatch.setattr(google, "fetch_jwks", lambda: jwks)
    calls = []

    def fake_resolve(provider, subject, email, user_agent, ip):
        calls.append((provider, subject, email))
        if resolve_exc is not None:
            raise resolve_exc
        if resolve_result is not None:
            return resolve_result
        raise google.ResolutionNotImplemented("stub in tests")

    monkeypatch.setattr(google, "resolve_login", fake_resolve)
    return calls


def test_callback_success_sets_session_cookie(
    client, monkeypatch, signing_key, jwks
):
    state, nonce = _start_flow(client)
    calls = _wire_callback(
        monkeypatch, signing_key, jwks, good_claims(nonce=nonce),
        resolve_result={"user_id": "u-1", "token": "raw-session-token"},
    )
    resp = client.get(
        f"/auth/google/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == "/"
    assert calls == [("google", "google-sub-42", "user@example.com")]
    set_cookie = resp.headers["set-cookie"]
    assert "todowiz_session=raw-session-token" in set_cookie
    assert "HttpOnly" in set_cookie and "Secure" in set_cookie
    assert "SameSite=lax" in set_cookie


def test_callback_not_invited_redirects_to_app(
    client, monkeypatch, signing_key, jwks
):
    state, nonce = _start_flow(client)
    calls = _wire_callback(
        monkeypatch, signing_key, jwks, good_claims(nonce=nonce),
        resolve_exc=google.AllowlistDenied("not on the allowlist"),
    )
    resp = client.get(
        f"/auth/google/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/?error=not_invited")
    assert calls == [("google", "google-sub-42", "user@example.com")]
    # No session is created for a denied sign-in.
    assert "todowiz_session" not in resp.headers.get("set-cookie", "")


def test_callback_unverified_email_refused(
    client, monkeypatch, signing_key, jwks
):
    state, nonce = _start_flow(client)
    calls = _wire_callback(
        monkeypatch, signing_key, jwks,
        good_claims(nonce=nonce, email_verified=False),
        resolve_result={"user_id": "u-1", "token": "t"},
    )
    resp = client.get(
        f"/auth/google/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert resp.status_code == 403
    assert resp.json() == {"error": "email_not_verified"}
    assert calls == []  # resolution never reached


def test_callback_bad_state_rejected(client, monkeypatch, signing_key, jwks):
    _start_flow(client)
    _wire_callback(monkeypatch, signing_key, jwks, good_claims())
    resp = client.get(
        "/auth/google/callback?code=abc&state=forged",
        follow_redirects=False,
    )
    assert resp.status_code == 400
    assert resp.json() == {"error": "invalid_state"}


def test_callback_provider_error_rejected(client):
    resp = client.get(
        "/auth/google/callback?error=access_denied", follow_redirects=False
    )
    assert resp.status_code == 400
    assert resp.json() == {"error": "oauth_failed"}
