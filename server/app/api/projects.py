"""Projects API (DES-22 API surface).

GET    /api/projects          list (paginated, limit/offset)
POST   /api/projects          create (name required, 200 cap)
PATCH  /api/projects/{id}     rename / reposition
DELETE /api/projects/{id}     soft delete; all tasks (live and
                              trashed) rehomed to Inbox
                              (project_id = null)

All queries are scoped to the authenticated user. Errors use
the contract shape {"error": code, "detail": ...}.
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import Project, Task, User

router = APIRouter(prefix="/api/projects", tags=["projects"])

def _user_id(user):
    # require_user returns a dict; test fakes may return an
    # ORM object. Accept both (same pattern as tasks.py).
    return user["id"] if isinstance(user, dict) else _user_id(user)


MAX_PROJECTS_PER_USER = 200
NAME_MAX = 200
POSITION_STEP = 1024.0


def _err(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


def _out(p: Project) -> dict:
    return {
        "id": str(p.id),
        "name": p.name,
        "position": p.position,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        "deleted_at": p.deleted_at.isoformat() if p.deleted_at else None,
    }


def _validate_name(raw):
    """Return (name, None) or (None, error response)."""
    if raw is None:
        return None, _err(422, "validation_error", "name is required")
    if not isinstance(raw, str):
        return None, _err(422, "validation_error", "name must be a string")
    name = raw.strip()
    if not name:
        return None, _err(422, "validation_error", "name is required")
    if len(name) > NAME_MAX:
        return None, _err(
            422, "validation_error", "name exceeds 200 characters"
        )
    return name, None


def _validate_position(raw):
    """Return (position, None) or (None, error response)."""
    try:
        return float(raw), None
    except (TypeError, ValueError):
        return None, _err(
            422, "validation_error", "position must be a number"
        )


def _get_owned(db: Session, user: User, project_id: uuid.UUID):
    return db.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.user_id == _user_id(user),
            Project.deleted_at.is_(None),
        )
    )


@router.get("")
def list_projects(
    limit: int = Query(100),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    rows = db.scalars(
        select(Project)
        .where(
            Project.user_id == _user_id(user),
            Project.deleted_at.is_(None),
        )
        .order_by(Project.position, Project.created_at, Project.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return [_out(p) for p in rows]


@router.post("", status_code=201, dependencies=[Depends(require_csrf)])
def create_project(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    name, err = _validate_name(payload.get("name"))
    if err is not None:
        return err

    count = db.scalar(
        select(func.count())
        .select_from(Project)
        .where(
            Project.user_id == _user_id(user),
            Project.deleted_at.is_(None),
        )
    )
    if count >= MAX_PROJECTS_PER_USER:
        return _err(
            409, "quota_exceeded", "project limit reached (200 per user)"
        )

    if payload.get("position") is None:
        current_max = db.scalar(
            select(func.max(Project.position)).where(
                Project.user_id == _user_id(user),
                Project.deleted_at.is_(None),
            )
        )
        position = 0.0 if current_max is None else current_max + POSITION_STEP
    else:
        position, err = _validate_position(payload["position"])
        if err is not None:
            return err

    project = Project(user_id=_user_id(user), name=name, position=position)
    db.add(project)
    db.commit()
    db.refresh(project)
    return _out(project)


@router.patch("/{project_id}", dependencies=[Depends(require_csrf)])
def update_project(
    project_id: uuid.UUID,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    project = _get_owned(db, user, project_id)
    if project is None:
        return _err(404, "not_found", "project not found")

    if "name" in payload:
        name, err = _validate_name(payload["name"])
        if err is not None:
            return err
        project.name = name
    if payload.get("position") is not None:
        position, err = _validate_position(payload["position"])
        if err is not None:
            return err
        project.position = position

    db.commit()
    db.refresh(project)
    return _out(project)


@router.delete("/{project_id}", dependencies=[Depends(require_csrf)])
def delete_project(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    project = _get_owned(db, user, project_id)
    if project is None:
        return _err(404, "not_found", "project not found")

    # Rehome ALL of the project's tasks to Inbox, as in V3
    # (DES-22): live and trashed alike. Trashed tasks keep
    # their deleted_at; only project_id changes, so a later
    # restore lands them in Inbox (coordinator ruling, Wave 2).
    db.execute(
        update(Task)
        .where(
            Task.project_id == project.id,
            Task.user_id == _user_id(user),
        )
        .values(project_id=None)
    )
    project.deleted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(project)
    return _out(project)
