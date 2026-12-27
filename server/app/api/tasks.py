"""Tasks API (DES-22 API surface).

GET    /api/tasks                 list live tasks (paginated);
                                  ?trash=1 lists the Trash;
                                  ?project_id=<uuid> filters
POST   /api/tasks                 create (title req, 500 cap;
                                  notes 10 KB cap; priority enum;
                                  10,000 tasks per user incl.
                                  Trash -> 409 quota_exceeded)
GET    /api/tasks/{id}            fetch one (live or trashed)
PATCH  /api/tasks/{id}            update; body carries the base
                                  `version` — a mismatch returns
                                  409 version_conflict with the
                                  current row; success increments
POST   /api/tasks/reorder         one ordered id list within a
                                  single ordering group (same
                                  project scope); positions are
                                  rewritten in one transaction
DELETE /api/tasks/{id}            soft delete (sets deleted_at)
POST   /api/tasks/{id}/restore    clears deleted_at (Trash only)
DELETE /api/tasks/{id}/permanent  hard delete incl. subtasks
                                  (Trash only)

All queries are scoped to the authenticated user; another
user's task is a 404. Errors use the contract shape
{"error": code, "detail": ...}.
"""

import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import Project, Subtask, Task

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

MAX_TASKS_PER_USER = 10_000  # incl. Trash (DES-22 limits table)
TITLE_MAX = 500
NOTES_MAX_BYTES = 10 * 1024
PRIORITIES = ("high", "med", "low")
POSITION_STEP = 1024.0


def _err(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


def _user_id(user) -> uuid.UUID:
    # require_user returns the user row as a dict; test fakes
    # pass ORM objects. Accept both.
    if isinstance(user, dict):
        return user["id"]
    return user.id


def _out(t: Task) -> dict:
    return {
        "id": str(t.id),
        "project_id": str(t.project_id) if t.project_id else None,
        "title": t.title,
        "notes": t.notes,
        "due": t.due.isoformat() if t.due else None,
        "priority": t.priority,
        "pinned": t.pinned,
        "pin_seq": t.pin_seq,
        "urgent": t.urgent,
        "done": t.done,
        "done_at": t.done_at.isoformat() if t.done_at else None,
        "position": t.position,
        "version": t.version,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        "deleted_at": t.deleted_at.isoformat() if t.deleted_at else None,
    }


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- field validators: each returns (value, error-or-None) ---


def _validate_title(raw):
    if raw is None:
        return None, _err(422, "validation_error", "title is required")
    if not isinstance(raw, str):
        return None, _err(422, "validation_error", "title must be a string")
    title = raw.strip()
    if not title:
        return None, _err(422, "validation_error", "title is required")
    if len(title) > TITLE_MAX:
        return None, _err(
            422, "validation_error", "title exceeds 500 characters"
        )
    return title, None


def _validate_notes(raw):
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        return None, _err(422, "validation_error", "notes must be a string")
    if len(raw.encode("utf-8")) > NOTES_MAX_BYTES:
        return None, _err(422, "validation_error", "notes exceed 10 KB")
    return raw, None


def _validate_priority(raw):
    if raw not in PRIORITIES:
        return None, _err(
            422,
            "validation_error",
            "priority must be one of: high, med, low",
        )
    return raw, None


def _validate_due(raw):
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        return None, _err(
            422, "validation_error", "due must be an ISO date string"
        )
    try:
        return date.fromisoformat(raw), None
    except ValueError:
        return None, _err(
            422, "validation_error", "due must be an ISO date (YYYY-MM-DD)"
        )


def _validate_bool(raw, field):
    if not isinstance(raw, bool):
        return None, _err(
            422, "validation_error", f"{field} must be a boolean"
        )
    return raw, None


def _validate_position(raw):
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None, _err(
            422, "validation_error", "position must be a number"
        )
    return float(raw), None


def _validate_project(db: Session, user_id: uuid.UUID, raw):
    """Resolve a project reference to a live, owned project id.

    None means Inbox. A reference to a missing, deleted, or
    foreign project is a payload validation failure (422).
    """
    if raw is None:
        return None, None
    try:
        project_id = uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError):
        return None, _err(
            422, "validation_error", "project_id must be a uuid or null"
        )
    found = db.scalar(
        select(Project.id).where(
            Project.id == project_id,
            Project.user_id == user_id,
            Project.deleted_at.is_(None),
        )
    )
    if found is None:
        return None, _err(422, "validation_error", "project not found")
    return project_id, None


# --- row access helpers ---


def _get_owned(db: Session, user_id: uuid.UUID, task_id: uuid.UUID):
    """Any task owned by the user, live or trashed."""
    return db.scalar(
        select(Task).where(Task.id == task_id, Task.user_id == user_id)
    )


def _get_live(db: Session, user_id: uuid.UUID, task_id: uuid.UUID):
    return db.scalar(
        select(Task).where(
            Task.id == task_id,
            Task.user_id == user_id,
            Task.deleted_at.is_(None),
        )
    )


def _get_trashed(db: Session, user_id: uuid.UUID, task_id: uuid.UUID):
    return db.scalar(
        select(Task).where(
            Task.id == task_id,
            Task.user_id == user_id,
            Task.deleted_at.is_not(None),
        )
    )


def _next_position(db: Session, user_id: uuid.UUID, project_id):
    """Sparse default: max position among live tasks in the
    same ordering group (project scope; None = Inbox) + step."""
    current_max = db.scalar(
        select(func.max(Task.position)).where(
            Task.user_id == user_id,
            Task.project_id.is_(project_id)
            if project_id is None
            else Task.project_id == project_id,
            Task.deleted_at.is_(None),
        )
    )
    return 0.0 if current_max is None else current_max + POSITION_STEP


def _next_pin_seq(db: Session, user_id: uuid.UUID) -> int:
    current_max = db.scalar(
        select(func.max(Task.pin_seq)).where(Task.user_id == user_id)
    )
    return 1 if current_max is None else current_max + 1


# --- endpoints ---


@router.get("")
def list_tasks(
    trash: int = Query(0),
    project_id: uuid.UUID | None = Query(None),
    limit: int = Query(100),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    stmt = select(Task).where(Task.user_id == _user_id(user))
    if trash:
        stmt = stmt.where(Task.deleted_at.is_not(None))
    else:
        stmt = stmt.where(Task.deleted_at.is_(None))
    if project_id is not None:
        stmt = stmt.where(Task.project_id == project_id)
    rows = db.scalars(
        stmt.order_by(Task.position, Task.created_at, Task.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return [_out(t) for t in rows]


@router.post("", status_code=201, dependencies=[Depends(require_csrf)])
def create_task(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    user_id = _user_id(user)

    title, err = _validate_title(payload.get("title"))
    if err is not None:
        return err
    notes, err = _validate_notes(payload.get("notes"))
    if err is not None:
        return err
    priority = "med"
    if payload.get("priority") is not None:
        priority, err = _validate_priority(payload["priority"])
        if err is not None:
            return err
    due, err = _validate_due(payload.get("due"))
    if err is not None:
        return err
    project_id, err = _validate_project(db, user_id, payload.get("project_id"))
    if err is not None:
        return err

    flags = {}
    for field in ("pinned", "urgent", "done"):
        flags[field] = False
        if payload.get(field) is not None:
            flags[field], err = _validate_bool(payload[field], field)
            if err is not None:
                return err

    # Quota counts every task the user owns, Trash included
    # (DES-22 limits table).
    count = db.scalar(
        select(func.count()).select_from(Task).where(Task.user_id == user_id)
    )
    if count >= MAX_TASKS_PER_USER:
        return _err(
            409, "quota_exceeded", "task limit reached (10000 per user)"
        )

    if payload.get("position") is not None:
        position, err = _validate_position(payload["position"])
        if err is not None:
            return err
    else:
        position = _next_position(db, user_id, project_id)

    task = Task(
        user_id=user_id,
        project_id=project_id,
        title=title,
        notes=notes,
        due=due,
        priority=priority,
        pinned=flags["pinned"],
        pin_seq=_next_pin_seq(db, user_id) if flags["pinned"] else 0,
        urgent=flags["urgent"],
        done=flags["done"],
        done_at=_now() if flags["done"] else None,
        position=position,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return _out(task)


@router.post("/reorder", dependencies=[Depends(require_csrf)])
def reorder_tasks(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    """Rewrite positions for one ordering group in a single
    transaction. The id list must be non-empty, duplicate-free,
    all live tasks of the caller, and all in the same project
    scope; positions become (index + 1) * 1024 in list order."""
    user_id = _user_id(user)
    raw_ids = payload.get("ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return _err(
            422, "validation_error", "ids must be a non-empty list"
        )
    ids = []
    for raw in raw_ids:
        try:
            ids.append(uuid.UUID(str(raw)))
        except (ValueError, AttributeError, TypeError):
            return _err(
                422, "validation_error", "ids must be task uuids"
            )
    if len(set(ids)) != len(ids):
        return _err(422, "validation_error", "ids must not repeat")

    rows = db.scalars(
        select(Task).where(Task.id.in_(ids), Task.user_id == user_id)
    ).all()
    by_id = {t.id: t for t in rows}
    if len(by_id) != len(ids) or any(
        by_id[i].deleted_at is not None for i in ids
    ):
        return _err(404, "not_found", "task not found")
    scopes = {by_id[i].project_id for i in ids}
    if len(scopes) != 1:
        return _err(
            422,
            "validation_error",
            "ids must all be in one ordering group (same project)",
        )

    # All validation is done above; the writes below commit or
    # roll back together.
    for index, task_id in enumerate(ids):
        by_id[task_id].position = (index + 1) * POSITION_STEP
    db.commit()
    for task_id in ids:
        db.refresh(by_id[task_id])
    return [_out(by_id[i]) for i in ids]


@router.get("/{task_id}")
def get_task(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    task = _get_owned(db, _user_id(user), task_id)
    if task is None:
        return _err(404, "not_found", "task not found")
    return _out(task)


@router.patch("/{task_id}", dependencies=[Depends(require_csrf)])
def update_task(
    task_id: uuid.UUID,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    user_id = _user_id(user)
    task = _get_live(db, user_id, task_id)
    if task is None:
        return _err(404, "not_found", "task not found")

    # Optimistic concurrency (DES-22): the client sends the
    # version its edit is based on. A mismatch returns the
    # current row so the client can re-apply on top of it.
    base_version = payload.get("version")
    if isinstance(base_version, bool) or not isinstance(base_version, int):
        return _err(
            422, "validation_error", "version (integer) is required"
        )
    if base_version != task.version:
        return JSONResponse(
            {
                "error": "version_conflict",
                "detail": "task was modified; re-apply on the current row",
                "task": _out(task),
            },
            status_code=409,
        )

    if "title" in payload:
        title, err = _validate_title(payload["title"])
        if err is not None:
            return err
        task.title = title
    if "notes" in payload:
        notes, err = _validate_notes(payload["notes"])
        if err is not None:
            return err
        task.notes = notes
    if "priority" in payload:
        priority, err = _validate_priority(payload["priority"])
        if err is not None:
            return err
        task.priority = priority
    if "due" in payload:
        due, err = _validate_due(payload["due"])
        if err is not None:
            return err
        task.due = due
    if "project_id" in payload:
        project_id, err = _validate_project(
            db, user_id, payload["project_id"]
        )
        if err is not None:
            return err
        task.project_id = project_id
    if "position" in payload and payload["position"] is not None:
        position, err = _validate_position(payload["position"])
        if err is not None:
            return err
        task.position = position
    if "urgent" in payload:
        urgent, err = _validate_bool(payload["urgent"], "urgent")
        if err is not None:
            return err
        task.urgent = urgent
    if "pinned" in payload:
        pinned, err = _validate_bool(payload["pinned"], "pinned")
        if err is not None:
            return err
        if pinned and not task.pinned:
            # Newly pinned tasks go on top of the pinned group.
            task.pin_seq = _next_pin_seq(db, user_id)
        elif not pinned:
            task.pin_seq = 0
        task.pinned = pinned
    if "done" in payload:
        done, err = _validate_bool(payload["done"], "done")
        if err is not None:
            return err
        if done and not task.done:
            task.done_at = _now()
        elif not done:
            task.done_at = None
        task.done = done

    task.version = task.version + 1
    db.commit()
    db.refresh(task)
    return _out(task)


@router.delete("/{task_id}", dependencies=[Depends(require_csrf)])
def delete_task(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    task = _get_live(db, _user_id(user), task_id)
    if task is None:
        return _err(404, "not_found", "task not found")
    task.deleted_at = _now()
    db.commit()
    db.refresh(task)
    return _out(task)


@router.post(
    "/{task_id}/restore", dependencies=[Depends(require_csrf)]
)
def restore_task(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    task = _get_trashed(db, _user_id(user), task_id)
    if task is None:
        return _err(404, "not_found", "task not found in Trash")
    task.deleted_at = None
    db.commit()
    db.refresh(task)
    return _out(task)


@router.delete(
    "/{task_id}/permanent", dependencies=[Depends(require_csrf)]
)
def delete_task_permanent(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    task = _get_trashed(db, _user_id(user), task_id)
    if task is None:
        return _err(404, "not_found", "task not found in Trash")
    snapshot = _out(task)
    # Subtasks go with the task (the FK cascades in Postgres;
    # delete explicitly so the behavior does not depend on the
    # dialect's FK enforcement).
    db.execute(delete(Subtask).where(Subtask.task_id == task.id))
    db.delete(task)
    db.commit()
    return snapshot
