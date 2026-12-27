"""Schema tests for A3: the SQLAlchemy metadata matches
DES-22's data model, the metadata creates cleanly on sqlite,
and the Alembic migration renders the expected Postgres DDL.
"""

import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import BigInteger, Float, Integer, create_engine, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    AllowlistEntry,
    AuditLog,
    Base,
    Identity,
    Project,
    Subtask,
    Task,
    User,
    UserSession,
    UserSettings,
)

SERVER_DIR = Path(__file__).resolve().parent.parent

EXPECTED_TABLES = {
    "users",
    "identities",
    "allowlist",
    "sessions",
    "projects",
    "tasks",
    "subtasks",
    "user_settings",
    "audit_log",
}


def test_all_nine_tables_present():
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_users_columns():
    users = Base.metadata.tables["users"]
    assert list(users.primary_key.columns) == [users.c.id]
    assert users.c.email.unique
    assert users.c.email.nullable is False
    # citext on the Postgres dialect
    assert users.c.email.type.compile(dialect=postgresql.dialect()) == "CITEXT"
    assert users.c.role.default.arg == "member"


def test_identities_uniques_and_indexes():
    identities = Base.metadata.tables["identities"]
    uniques = {
        tuple(c.name for c in uq.columns)
        for uq in identities.constraints
        if uq.__class__.__name__ == "UniqueConstraint"
    }
    assert ("provider", "subject") in uniques
    assert identities.c.email.index
    assert identities.c.user_id.index


def test_sessions_token_hash_unique():
    sessions = Base.metadata.tables["sessions"]
    assert sessions.c.token_hash.unique
    assert sessions.c.user_id.index
    assert sessions.c.revoked_at.nullable


def test_tasks_columns():
    tasks = Base.metadata.tables["tasks"]
    assert isinstance(tasks.c.pin_seq.type, BigInteger)
    assert isinstance(tasks.c.position.type, Float)
    assert isinstance(tasks.c.version.type, Integer)
    assert tasks.c.version.default.arg == 1
    assert tasks.c.pin_seq.default.arg == 0
    assert tasks.c.priority.default.arg == "med"
    assert tasks.c.title.type.length == 500
    assert tasks.c.deleted_at.nullable
    assert tasks.c.done_at.nullable
    assert tasks.c.user_id.index
    assert tasks.c.project_id.nullable


def test_settings_and_audit_shape():
    settings = Base.metadata.tables["user_settings"]
    assert list(settings.primary_key.columns) == [settings.c.user_id]
    audit = Base.metadata.tables["audit_log"]
    assert isinstance(audit.c.id.type, BigInteger)
    assert audit.c.id.autoincrement
    assert audit.c.user_id.nullable


def test_allowlist_pk_is_email():
    allowlist = Base.metadata.tables["allowlist"]
    assert list(allowlist.primary_key.columns) == [allowlist.c.email]


def test_create_all_and_roundtrip_on_sqlite():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        user = User(email="owner@example.com", role="admin")
        db.add(user)
        db.flush()

        db.add(AllowlistEntry(email="owner@example.com", added_by=user.id))
        db.add(
            Identity(
                user_id=user.id,
                provider="google",
                subject="sub-123",
                email="owner@example.com",
            )
        )
        db.add(
            UserSession(
                user_id=user.id,
                token_hash="a" * 64,
                csrf_hash="b" * 64,
                expires_at=now + timedelta(days=30),
            )
        )
        project = Project(user_id=user.id, name="Inbox test")
        db.add(project)
        db.flush()

        task = Task(user_id=user.id, project_id=project.id, title="Write spec")
        db.add(task)
        db.flush()
        assert isinstance(task.id, uuid.UUID)
        assert task.version == 1
        assert task.pin_seq == 0
        assert task.priority == "med"
        assert task.pinned is False

        db.add(Subtask(task_id=task.id, user_id=user.id, title="Step 1"))
        db.add(UserSettings(user_id=user.id, settings={"dark": True}))
        db.add(
            AuditLog(user_id=user.id, event="login_success", provider="google")
        )
        db.commit()

        assert db.scalar(select(User)) is not None
        assert db.scalars(select(Task)).one().title == "Write spec"
        assert db.scalars(select(Subtask)).one().task_id == task.id
        assert db.scalars(select(UserSettings)).one().settings == {"dark": True}


def test_migration_offline_sql():
    """alembic upgrade --sql must render the full Postgres DDL
    (no live Postgres is available in this environment)."""
    alembic = Path(sys.executable).with_name("alembic")
    cmd = [str(alembic)] if alembic.exists() else [sys.executable, "-m", "alembic"]
    env = dict(os.environ)
    env["DATABASE_URL"] = "postgresql+psycopg://todowiz:dummy@localhost/todowiz"
    proc = subprocess.run(
        cmd + ["upgrade", "head", "--sql"],
        cwd=SERVER_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    sql = proc.stdout
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table}" in sql
    assert 'CREATE EXTENSION IF NOT EXISTS "citext"' in sql
    assert "gen_random_uuid()" in sql
    assert "CITEXT" in sql
    assert "JSONB" in sql
    assert "BIGSERIAL" in sql
    # Downgrade path renders too.
    proc = subprocess.run(
        cmd + ["downgrade", "head:base", "--sql"],
        cwd=SERVER_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "DROP TABLE tasks" in proc.stdout
