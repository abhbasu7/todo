"""Google OIDC sign-in (DES-22 Auth flows).

Authorization-code flow with PKCE (S256), state and nonce,
built on authlib's JOSE implementation for ID-token
verification against Google's JWKS (signature, iss, aud,
exp). State, nonce and the PKCE verifier travel in short-
lived HMAC-signed cookies (keyed by SESSION_SECRET), so the
flow needs no server-side session middleware. email_verified
must be true or sign-in is refused. On success the flow hands
off to resolution.resolve_login() (task B4).
"""
import base64
import hashlib
import hmac
import secrets
import time
from urllib.parse import urlencode

import httpx
from authlib.jose import JsonWebKey, jwt
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.config import get_settings

from . import sessions as session_service
from .resolution import (
    AllowlistDenied,
    ResolutionNotImplemented,
    audit_event,
    resolve_login,
)

router = APIRouter()

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPES = "openid email profile"

_STATE_COOKIE = "tw_oauth_state"
_NONCE_COOKIE = "tw_oauth_nonce"
_VERIFIER_COOKIE = "tw_oauth_verifier"
_FLOW_COOKIE_MAX_AGE = 600  # 10 minutes to complete the flow
_FLOW_COOKIES = (_STATE_COOKIE, _NONCE_COOKIE, _VERIFIER_COOKIE)

_jwks_cache = {"fetched_at": 0.0, "jwks": None}
_JWKS_TTL = 3600


class OAuthRefused(Exception):
    def __init__(self, error, status_code=400):
        super().__init__(error)
        self.error = error
        self.status_code = status_code


def _error(error, status_code):
    return JSONResponse({"error": error}, status_code=status_code)


# -- signed flow cookies -------------------------------------------------

def _sign(value: str) -> str:
    secret = get_settings().session_secret.encode("utf-8")
    sig = hmac.new(secret, value.encode("utf-8"), hashlib.sha256).hexdigest()
    return value + "." + sig


def _unsign(signed):
    if not signed or "." not in signed:
        return None
    value, sig = signed.rsplit(".", 1)
    secret = get_settings().session_secret.encode("utf-8")
    expected = hmac.new(
        secret, value.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return value if hmac.compare_digest(sig, expected) else None


def _set_flow_cookie(response, name, value):
    response.set_cookie(
        name,
        _sign(value),
        max_age=_FLOW_COOKIE_MAX_AGE,
        path="/auth/google",
        httponly=True,
        secure=True,
        samesite="lax",
    )


def _clear_flow_cookies(response):
    for name in _FLOW_COOKIES:
        response.delete_cookie(
            name, path="/auth/google", httponly=True, secure=True,
            samesite="lax",
        )


def _client_ip(request) -> str:
    return request.client.host if request.client else ""


def _user_agent(request) -> str:
    return request.headers.get("user-agent", "")


# -- token exchange + ID-token verification (patched in tests) -----------

def exchange_code(code: str, code_verifier: str) -> dict:
    settings = get_settings()
    resp = httpx.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": settings.base_url + "/auth/google/callback",
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        },
        timeout=10.0,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_jwks() -> dict:
    now = time.time()
    if (
        _jwks_cache["jwks"] is not None
        and now - _jwks_cache["fetched_at"] < _JWKS_TTL
    ):
        return _jwks_cache["jwks"]
    resp = httpx.get(JWKS_URL, timeout=10.0)
    resp.raise_for_status()
    _jwks_cache["jwks"] = resp.json()
    _jwks_cache["fetched_at"] = now
    return _jwks_cache["jwks"]


def verify_id_token(id_token: str, jwks: dict, client_id: str, nonce: str):
    """Verify signature (JWKS), iss, aud and exp via authlib;
    then the nonce. Returns the claims dict or raises
    OAuthRefused."""
    key_set = JsonWebKey.import_key_set(jwks)
    claims_options = {
        "iss": {"essential": True, "values": list(ISSUERS)},
        "aud": {"essential": True, "value": client_id},
        "exp": {"essential": True},
    }
    try:
        claims = jwt.decode(id_token, key_set, claims_options=claims_options)
        claims.validate()
    except Exception:
        raise OAuthRefused("invalid_id_token", status_code=401)
    if claims.get("nonce") != nonce:
        raise OAuthRefused("invalid_id_token", status_code=401)
    return dict(claims)


# -- routes ---------------------------------------------------------------

@router.get("/auth/google/login")
def google_login():
    settings = get_settings()
    if not settings.google_client_id:
        return _error("oauth_not_configured", 500)
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.base_url + "/auth/google/callback",
        "response_type": "code",
        "scope": SCOPES,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    response = RedirectResponse(
        AUTH_URL + "?" + urlencode(params), status_code=302
    )
    _set_flow_cookie(response, _STATE_COOKIE, state)
    _set_flow_cookie(response, _NONCE_COOKIE, nonce)
    _set_flow_cookie(response, _VERIFIER_COOKIE, verifier)
    return response


@router.get("/auth/google/callback")
def google_callback(request: Request, code: str = "", state: str = "",
                    error: str = ""):
    if error or not code:
        return _error("oauth_failed", 400)
    expected_state = _unsign(request.cookies.get(_STATE_COOKIE))
    if expected_state is None or not hmac.compare_digest(expected_state, state):
        return _error("invalid_state", 400)
    nonce = _unsign(request.cookies.get(_NONCE_COOKIE))
    verifier = _unsign(request.cookies.get(_VERIFIER_COOKIE))
    if nonce is None or verifier is None:
        return _error("invalid_state", 400)

    settings = get_settings()
    try:
        token_response = exchange_code(code, verifier)
    except Exception:
        return _error("token_exchange_failed", 502)
    id_token = token_response.get("id_token")
    if not id_token:
        return _error("invalid_id_token", 401)
    try:
        claims = verify_id_token(
            id_token, fetch_jwks(), settings.google_client_id, nonce
        )
    except OAuthRefused as refused:
        return _error(refused.error, refused.status_code)
    except Exception:
        return _error("jwks_unavailable", 502)

    if claims.get("email_verified") is not True:
        audit_event(
            "login_failure", provider="google",
            ip=_client_ip(request), user_agent=_user_agent(request),
        )
        return _error("email_not_verified", 403)
    email = claims.get("email")
    subject = claims.get("sub")
    if not email or not subject:
        return _error("invalid_id_token", 401)

    try:
        result = resolve_login(
            "google", subject, email, _user_agent(request),
            _client_ip(request),
        )
    except AllowlistDenied:
        # resolve_login already wrote the allowlist_denied audit
        # row. Send the user back to the app, whose signed-out
        # screen reads ?error=not_invited and explains.
        return RedirectResponse(
            settings.base_url + "/?error=not_invited", status_code=302
        )
    except ResolutionNotImplemented:
        return _error("not_implemented", 501)

    response = RedirectResponse("/", status_code=302)
    session_service.set_session_cookie(response, result["token"])
    _clear_flow_cookies(response)
    return response
