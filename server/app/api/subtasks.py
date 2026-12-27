"""Subtasks API (DES-22 API surface).

POST   /api/tasks/{task_id}/subtasks   create (title required,
                                       500 cap; priority enum,
                                       default med; position
                                       sparse max + 1024 within
                                       the task)
PATCH  /api/subtasks/{id}              title / done / priority
DELETE /api/subtasks/{id}              hard delete
POST   /api/subtasks/reorder           {"task_id": ..., "ids":
                                       [...]} — positions are
                                       rewritten in one
                                       transaction; extra
                                       payload keys are ignored

Subtasks are only reachable through live tasks owned by the
caller: a trashed (or foreign, or missing) parent task is a
404, and so is another user's subtask. The subtask model has
no completed_at column (DES-22 subtask fields), so `done`
transitions only flip the flag; updated_at moves via the
model's onupdate default. Errors use the contract shape
{"error": code, "detail": ...}.
"""

import uuid

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import require_csrf, require_user
from app.db import get_db
from app.models import Subtask, Task

router = APIRouter(tags=["subtasks"])

TITLE_MAX = 500
PRIORITIES = ("high", "med", "low")
POSITION_STEP = 1024.0


def _err(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


def _user_id(user) -> uuid.UUID:
    # require_user returns the user row as a dict; test fakes
    # pass ORM objects. Accept both (tasks.py pattern).
    if isinstance(user, dict):
        return user["id"]
    return user.id


def _out(s: Subtask) -> dict:
    return {
        "id": str(s.id),
        "task_id": str(s.task_id),
        "title": s.title,
        "done": s.done,
        "priority": s.priority,
        "position": s.position,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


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


def _validate_priority(raw):
    if raw not in PRIORITIES:
        return None, _err(
            422,
            "validation_error",
            "priority must be one of: high, med, low",
        )
    return raw, None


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


def _get_live_task(db: Session, user_id: uuid.UUID, task_id: uuid.UUID):
    """The parent task, only when live and owned by the caller."""
    return db.scalar(
        select(Task).where(
            Task.id == task_id,
            Task.user_id == user_id,
            Task.deleted_at.is_(None),
        )
    )


def _get_owned_subtask(db: Session, user_id: uuid.UUID, subtask_id: uuid.UUID):
    """A subtask of a live task owned by the caller."""
    return db.scalar(
        select(Subtask)
        .join(Task, Subtask.task_id == Task.id)
        .where(
            Subtask.id == subtask_id,
            Subtask.user_id == user_id,
            Task.user_id == user_id,
            Task.deleted_at.is_(None),
        )
    )


@router.post(
    "/api/tasks/{task_id}/subtasks",
    status_code=201,
    dependencies=[Depends(require_csrf)],
)
def create_subtask(
    task_id: uuid.UUID,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    user_id = _user_id(user)
    task = _get_live_task(db, user_id, task_id)
    if task is None:
        return _err(404, "not_found", "task not found")

    title, err = _validate_title(payload.get("title"))
    if err is not None:
        return err
    priority = "med"
    if payload.get("priority") is not None:
        priority, err = _validate_priority(payload["priority"])
        if err is not None:
            return err
    done = False
    if payload.get("done") is not None:
        done, err = _validate_bool(payload["done"], "done")
        if err is not None:
            return err

    if payload.get("position") is not None:
        position, err = _validate_position(payload["position"])
        if err is not None:
            return err
    else:
        current_max = db.scalar(
            select(func.max(Subtask.position)).where(
                Subtask.task_id == task.id
            )
        )
        position = 0.0 if current_max is None else current_max + POSITION_STEP

    subtask = Subtask(
        user_id=user_id,
        task_id=task.id,
        title=title,
        done=done,
        priority=priority,
        position=position,
    )
    db.add(subtask)
    db.commit()
    db.refresh(subtask)
    return _out(subtask)


@router.post("/api/subtasks/reorder", dependencies=[Depends(require_csrf)])
def reorder_subtasks(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    """Rewrite positions for the subtasks of one task in a
    single transaction. Canonical payload: {"task_id": ...,
    "ids": [...]}; extra keys (e.g. a redundant "subtask_ids")
    are ignored. Every id must belong to that task and the
    caller; positions become (index + 1) * 1024 in list order."""
    user_id = _user_id(user)

    raw_task_id = payload.get("task_id")
    try:
        task_id = uuid.UUID(str(raw_task_id))
    except (ValueError, AttributeError, TypeError):
        return _err(422, "validation_error", "task_id must be a uuid")
    task = _get_live_task(db, user_id, task_id)
    if task is None:
        return _err(404, "not_found", "task not found")

    raw_ids = payload.get("ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return _err(422, "validation_error", "ids must be a non-empty list")
    ids = []
    for raw in raw_ids:
        try:
            ids.append(uuid.UUID(str(raw)))
        except (ValueError, AttributeError, TypeError):
            return _err(422, "validation_error", "ids must be subtask uuids")
    if len(set(ids)) != len(ids):
        return _err(422, "validation_error", "ids must not repeat")

    rows = db.scalars(
        select(Subtask).where(
            Subtask.id.in_(ids),
            Subtask.task_id == task.id,
            Subtask.user_id == user_id,
        )
    ).all()
    by_id = {s.id: s for s in rows}
    if len(by_id) != len(ids):
        return _err(404, "not_found", "subtask not found")

    # All validation is done above; the writes below commit or
    # roll back together.
    for index, subtask_id in enumerate(ids):
        by_id[subtask_id].position = (index + 1) * POSITION_STEP
    db.commit()
    for subtask_id in ids:
        db.refresh(by_id[subtask_id])
    return [_out(by_id[i]) for i in ids]


@router.patch("/api/subtasks/{subtask_id}", dependencies=[Depends(require_csrf)])
def update_subtask(
    subtask_id: uuid.UUID,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    subtask = _get_owned_subtask(db, _user_id(user), subtask_id)
    if subtask is None:
        return _err(404, "not_found", "subtask not found")

    if "title" in payload:
        title, err = _validate_title(payload["title"])
        if err is not None:
            return err
        subtask.title = title
    if "priority" in payload:
        priority, err = _validate_priority(payload["priority"])
        if err is not None:
            return err
        subtask.priority = priority
    if "done" in payload:
        done, err = _validate_bool(payload["done"], "done")
        if err is not None:
            return err
        subtask.done = done
    if payload.get("position") is not None:
        position, err = _validate_position(payload["position"])
        if err is not None:
            return err
        subtask.position = position

    db.commit()
    db.refresh(subtask)
    return _out(subtask)


@router.delete(
    "/api/subtasks/{subtask_id}", dependencies=[Depends(require_csrf)]
)
def delete_subtask(
    subtask_id: uuid.UUID,
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    subtask = _get_owned_subtask(db, _user_id(user), subtask_id)
    if subtask is None:
        return _err(404, "not_found", "subtask not found")
    snapshot = _out(subtask)
    db.delete(subtask)
    db.commit()
    return snapshot
