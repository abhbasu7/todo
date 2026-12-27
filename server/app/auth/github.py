"""GitHub OAuth sign-in (DES-22 Auth flows).

Authorization-code flow with state and PKCE (S256), mirroring
google.py. GitHub issues no ID token: after the code exchange
the flow reads GET /user for the subject id and
GET /user/emails for the email, taking the entry that is both
primary and verified; without one, sign-in is refused. State
and the PKCE verifier travel in short-lived HMAC-signed
cookies (keyed by SESSION_SECRET), so the flow needs no
server-side session middleware. On success the flow hands off
to resolution.resolve_login() (task B4).
"""
import base64
import hashlib
import hmac
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.config import get_settings

from . import sessions as session_service
from .google import _sign, _unsign
from .resolution import (
    AllowlistDenied,
    ResolutionNotImplemented,
    audit_event,
    resolve_login,
)

router = APIRouter()

AUTH_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"
USER_URL = "https://api.github.com/user"
EMAILS_URL = "https://api.github.com/user/emails"
SCOPES = "read:user user:email"

_STATE_COOKIE = "tw_gh_state"
_VERIFIER_COOKIE = "tw_gh_verifier"
_FLOW_COOKIE_MAX_AGE = 600  # 10 minutes to complete the flow
_FLOW_COOKIES = (_STATE_COOKIE, _VERIFIER_COOKIE)


def _error(error, status_code):
    return JSONResponse({"error": error}, status_code=status_code)


# -- signed flow cookies -------------------------------------------------

def _set_flow_cookie(response, name, value):
    response.set_cookie(
        name,
        _sign(value),
        max_age=_FLOW_COOKIE_MAX_AGE,
        path="/auth/github",
        httponly=True,
        secure=True,
        samesite="lax",
    )


def _clear_flow_cookies(response):
    for name in _FLOW_COOKIES:
        response.delete_cookie(
            name, path="/auth/github", httponly=True, secure=True,
            samesite="lax",
        )


def _client_ip(request) -> str:
    return request.client.host if request.client else ""


def _user_agent(request) -> str:
    return request.headers.get("user-agent", "")


# -- provider calls (patched in tests) ------------------------------------

def exchange_code(code: str, code_verifier: str) -> dict:
    settings = get_settings()
    resp = httpx.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": settings.github_client_id,
            "client_secret": settings.github_client_secret,
            "redirect_uri": settings.base_url + "/auth/github/callback",
            "code_verifier": code_verifier,
        },
        headers={"Accept": "application/json"},
        timeout=10.0,
    )
    resp.raise_for_status()
    body = resp.json()
    if "error" in body or not body.get("access_token"):
        raise ValueError("github token exchange failed: %r" % body.get("error"))
    return body


def _api_headers(access_token: str) -> dict:
    return {
        "Authorization": "Bearer " + access_token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def fetch_user(access_token: str) -> dict:
    resp = httpx.get(
        USER_URL, headers=_api_headers(access_token), timeout=10.0
    )
    resp.raise_for_status()
    return resp.json()


def fetch_emails(access_token: str) -> list:
    resp = httpx.get(
        EMAILS_URL, headers=_api_headers(access_token), timeout=10.0
    )
    resp.raise_for_status()
    return resp.json()


def select_primary_verified_email(emails):
    """The primary + verified email address, or None (DES-22:
    no such entry = sign-in refused)."""
    for entry in emails:
        if entry.get("primary") and entry.get("verified"):
            return entry.get("email")
    return None


# -- routes ---------------------------------------------------------------

@router.get("/auth/github/login")
def github_login():
    settings = get_settings()
    if not settings.github_client_id:
        return _error("oauth_not_configured", 500)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    params = {
        "client_id": settings.github_client_id,
        "redirect_uri": settings.base_url + "/auth/github/callback",
        "scope": SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    response = RedirectResponse(
        AUTH_URL + "?" + urlencode(params), status_code=302
    )
    _set_flow_cookie(response, _STATE_COOKIE, state)
    _set_flow_cookie(response, _VERIFIER_COOKIE, verifier)
    return response


@router.get("/auth/github/callback")
def github_callback(request: Request, code: str = "", state: str = "",
                    error: str = ""):
    if error or not code:
        return _error("oauth_failed", 400)
    expected_state = _unsign(request.cookies.get(_STATE_COOKIE))
    if expected_state is None or not hmac.compare_digest(expected_state, state):
        return _error("invalid_state", 400)
    verifier = _unsign(request.cookies.get(_VERIFIER_COOKIE))
    if verifier is None:
        return _error("invalid_state", 400)

    try:
        token_response = exchange_code(code, verifier)
    except Exception:
        return _error("token_exchange_failed", 502)
    access_token = token_response["access_token"]
    try:
        profile = fetch_user(access_token)
        emails = fetch_emails(access_token)
    except Exception:
        return _error("github_api_failed", 502)

    subject = profile.get("id")
    if subject is None:
        return _error("github_api_failed", 502)
    email = select_primary_verified_email(emails)
    if not email:
        audit_event(
            "login_failure", provider="github",
            ip=_client_ip(request), user_agent=_user_agent(request),
        )
        return _error("no_verified_email", 403)

    settings = get_settings()
    try:
        result = resolve_login(
            "github", str(subject), email, _user_agent(request),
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
