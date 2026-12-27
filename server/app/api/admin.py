"""Administrator allowlist API (DES-22 API surface).

GET    /api/admin/allowlist           list entries (email,
                                      added_by, created_at)
POST   /api/admin/allowlist           add {email} — validated,
                                      409 when already present
DELETE /api/admin/allowlist/{email}   remove — 404 when absent

Every route requires the admin role (require_admin). Adds
and removals write audit_log rows (allowlist_added /
allowlist_removed) in the same transaction, via a
models-based write (the models equivalent of
app.auth.resolution.audit_event). Auth events only — the
audit row records the acting administrator and the event,
never todo content.

Errors use the contract shape {"error": code, "detail": ...}.
"""

import re

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import require_admin, require_csrf
from app.db import get_db
from app.models import AllowlistEntry, AuditLog

router = APIRouter(prefix="/api/admin", tags=["admin"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _err(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


def _user_id(user):
    # require_user returns the user row as a dict; test fakes
    # pass ORM objects. Accept both (tasks.py pattern).
    if isinstance(user, dict):
        return user["id"]
    return user.id


def _validate_email(raw):
    if raw is None:
        return None, _err(422, "validation_error", "email is required")
    if not isinstance(raw, str):
        return None, _err(422, "validation_error", "email must be a string")
    email = raw.strip()
    if not email or len(email) > 254 or not _EMAIL_RE.match(email):
        return None, _err(422, "validation_error", "email is not valid")
    return email, None


def _find(db: Session, email: str):
    """Case-insensitive lookup, mirroring the citext column."""
    return db.scalar(
        select(AllowlistEntry).where(
            func.lower(AllowlistEntry.email) == email.lower()
        )
    )


def _out(entry: AllowlistEntry) -> dict:
    return {
        "email": entry.email,
        "added_by": str(entry.added_by) if entry.added_by else None,
        "created_at": entry.created_at.isoformat()
        if entry.created_at
        else None,
    }


@router.get("/allowlist")
def list_allowlist(
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    rows = db.scalars(
        select(AllowlistEntry)
        .order_by(AllowlistEntry.created_at, AllowlistEntry.email)
        .limit(limit)
        .offset(offset)
    ).all()
    return [_out(e) for e in rows]


@router.post(
    "/allowlist", status_code=201, dependencies=[Depends(require_csrf)]
)
def add_to_allowlist(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    email, err = _validate_email(payload.get("email"))
    if err is not None:
        return err
    if _find(db, email) is not None:
        return _err(409, "conflict", "email is already on the allowlist")

    entry = AllowlistEntry(email=email, added_by=_user_id(admin))
    db.add(entry)
    db.add(
        AuditLog(user_id=_user_id(admin), event="allowlist_added")
    )
    db.commit()
    db.refresh(entry)
    return _out(entry)


@router.delete(
    "/allowlist/{email}", dependencies=[Depends(require_csrf)]
)
def remove_from_allowlist(
    email: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    entry = _find(db, email.strip())
    if entry is None:
        return _err(404, "not_found", "email is not on the allowlist")
    snapshot = _out(entry)
    db.delete(entry)
    db.add(
        AuditLog(user_id=_user_id(admin), event="allowlist_removed")
    )
    db.commit()
    return snapshot
