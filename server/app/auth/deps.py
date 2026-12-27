"""FastAPI dependencies implementing the CONTRACTS.md auth
interface consumed by app/api/.

Errors are raised as HTTPException with a detail dict of
{"error": <stable_code>, "detail": ...}; shaping the final
response body to the contract form is an app-level exception
handler in main.py (coordinator).
"""
from fastapi import Depends, HTTPException, Request

from . import sessions as session_service


def _unauthorized():
    return HTTPException(
        status_code=401,
        detail={"error": "unauthorized", "detail": "live session required"},
    )


def require_user(request: Request):
    """Return the authenticated user's row (dict); 401 when
    no live session cookie is present. Also stashes the
    session row on request.state.session for downstream use."""
    token = request.cookies.get(session_service.COOKIE_NAME)
    session = session_service.get_session(token)
    if session is None:
        raise _unauthorized()
    user = session_service.get_session_user(token)
    if user is None:
        raise _unauthorized()
    request.state.session = session
    return user


def require_admin(user=Depends(require_user)):
    """require_user plus the admin role check (403)."""
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=403,
            detail={"error": "forbidden", "detail": "admin role required"},
        )
    return user


def require_csrf(request: Request, user=Depends(require_user)):
    """Validate the X-CSRF-Token header against the session's
    csrf_hash. Dependency for non-GET /api routes."""
    session = getattr(request.state, "session", None)
    presented = request.headers.get("X-CSRF-Token")
    if session is None or not session_service.verify_csrf(session, presented):
        raise HTTPException(
            status_code=403,
            detail={"error": "csrf_failed", "detail": "bad CSRF token"},
        )
    return True
