"""Sessions API (DES-22 API surface).

GET    /api/sessions        the caller's live sessions: id,
                            created_at, last_seen_at,
                            user_agent, ip, and a "current"
                            flag for the session making the
                            request
DELETE /api/sessions/{id}   revoke one of the caller's
                            sessions (404 for another user's);
                            revoking the current session is
                            allowed and behaves like logout

The current session is the one require_user stashed on
request.state.session. Revocation is a models-level update
through the request's database session, the same write
app.auth.sessions.revoke_session performs; listing has no
counterpart in the auth service, so both live here for one
consistent data path. A session_revoked audit row is
written with the revocation (DES-22 audit events).

Errors use the contract shape {"error": code, "detail": ...}.
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import AuditLog, UserSession

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _err(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


def _user_id(user):
    # require_user returns the user row as a dict; test fakes
    # pass ORM objects. Accept both (tasks.py pattern).
    if isinstance(user, dict):
        return user["id"]
    return user.id


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt):
    # Postgres returns aware datetimes; sqlite returns naive
    # ones for the same column type (auth._schema pattern).
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _current_session_id(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        return None
    raw = session.get("id") if isinstance(session, dict) else getattr(
        session, "id", None
    )
    return str(raw) if raw is not None else None


def _out(s: UserSession, current_id) -> dict:
    return {
        "id": str(s.id),
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "last_seen_at": s.last_seen_at.isoformat() if s.last_seen_at else None,
        "user_agent": s.user_agent,
        "ip": s.ip,
        "current": current_id is not None and str(s.id) == current_id,
    }


@router.get("")
def list_sessions(
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    now = _now()
    rows = db.scalars(
        select(UserSession)
        .where(
            UserSession.user_id == _user_id(user),
            UserSession.revoked_at.is_(None),
        )
        .order_by(UserSession.created_at.desc(), UserSession.id)
    ).all()
    # Expiry is filtered in Python: comparing an aware bound
    # against sqlite's naive stored values is dialect-fragile,
    # and a user's live session count is small by design.
    live = [s for s in rows if _aware(s.expires_at) > now]
    current_id = _current_session_id(request)
    return [_out(s, current_id) for s in live]


@router.delete(
    "/{session_id}", dependencies=[Depends(require_csrf)]
)
def revoke_session(
    session_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    user_id = _user_id(user)
    current_id = _current_session_id(request)
    session = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
    )
    if session is None:
        return _err(404, "not_found", "session not found")
    session.revoked_at = _now()
    db.add(
        AuditLog(user_id=user_id, event="session_revoked")
    )
    db.commit()
    db.refresh(session)
    return _out(session, current_id)
