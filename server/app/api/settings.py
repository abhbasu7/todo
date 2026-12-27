"""User settings API (DES-22 API surface).

GET /api/settings   {"settings": {...}} — the stored
                    user_settings jsonb, {} when unset
PUT /api/settings   replaces the stored object. The body
                    must be a JSON object of at most 10 KB
                    serialized; it is schemaless jsonb per
                    DES-22 (the frontend sends the subset
                    dark / viewMode / projectScope / listW /
                    detailCollapsed / controlsCollapsed /
                    disclaimerAcceptedAt, but any keys are
                    accepted).

Errors use the contract shape {"error": code, "detail": ...}.
"""

import json

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import UserSettings

router = APIRouter(prefix="/api/settings", tags=["settings"])

MAX_SETTINGS_BYTES = 10 * 1024


def _err(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


def _user_id(user):
    # require_user returns the user row as a dict; test fakes
    # pass ORM objects. Accept both (tasks.py pattern).
    if isinstance(user, dict):
        return user["id"]
    return user.id


def _get_row(db: Session, user_id):
    return db.scalar(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )


@router.get("")
def get_settings(db: Session = Depends(get_db), user=Depends(require_user)):
    row = _get_row(db, _user_id(user))
    return {"settings": row.settings if row is not None else {}}


@router.put("", dependencies=[Depends(require_csrf)])
def put_settings(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    if not isinstance(payload, dict):
        return _err(
            422, "validation_error", "settings must be a JSON object"
        )
    if len(json.dumps(payload).encode("utf-8")) > MAX_SETTINGS_BYTES:
        return _err(422, "validation_error", "settings exceed 10 KB")

    user_id = _user_id(user)
    row = _get_row(db, user_id)
    if row is None:
        row = UserSettings(user_id=user_id, settings=payload)
        db.add(row)
    else:
        # Replace, not merge: the client sends the full
        # persisted UI state on every write.
        row.settings = payload
    db.commit()
    db.refresh(row)
    return {"settings": row.settings}
