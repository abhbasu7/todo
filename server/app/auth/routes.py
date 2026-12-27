"""Auth routes that are not provider flows: /api/me and
/auth/logout. The coordinator mounts this router (and the
provider routers from google.py / github.py) in main.py.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import sessions as session_service
from ._schema import get_engine, identities
from .deps import require_user
from .resolution import audit_event

router = APIRouter()


def _iso(value):
    return value.isoformat() if value is not None else None


def _user_json(user):
    return {
        "id": str(user["id"]),
        "email": user["email"],
        "display_name": user["display_name"],
        "role": user["role"],
        "created_at": _iso(user["created_at"]),
        "last_login_at": _iso(user["last_login_at"]),
    }


@router.get("/api/me")
def me(request: Request, user=Depends(require_user)):
    """User, identities, role, and the session's CSRF token
    (DES-22 API surface). The CSRF token is derived from the
    session token, never stored recoverable."""
    token = request.cookies.get(session_service.COOKIE_NAME)
    with get_engine().connect() as conn:
        rows = conn.execute(
            select(identities)
            .where(identities.c.user_id == user["id"])
            .order_by(identities.c.created_at.asc())
        ).mappings().all()
    return {
        "user": _user_json(user),
        "identities": [
            {
                "provider": row["provider"],
                "subject": row["subject"],
                "email": row["email"],
                "created_at": _iso(row["created_at"]),
            }
            for row in rows
        ],
        "role": user["role"],
        "csrf_token": session_service.derive_csrf_token(token),
    }


@router.post("/auth/logout")
def logout(request: Request):
    """Revoke the session server-side and clear the cookie.
    Idempotent: no live session still returns ok. A live
    session's logout is audit-logged (DES-22)."""
    token = request.cookies.get(session_service.COOKIE_NAME)
    if token:
        session = session_service.get_session(token)
        session_service.revoke_token(token)
        if session is not None:
            audit_event(
                "logout",
                user_id=session["user_id"],
                ip=request.client.host if request.client else "",
                user_agent=request.headers.get("user-agent", ""),
            )
    response = JSONResponse({"status": "ok"})
    session_service.clear_session_cookie(response)
    return response
