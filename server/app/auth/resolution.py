"""Account resolution at provider callback (DES-22).

Implements the DES-22 resolution order for both providers:

    resolve_login(provider, subject, email, user_agent, ip)
        -> {"user_id": <uuid str>, "token": <raw session token>}

    1. (provider, subject) known -> log that user in.
    2. Else the verified email matches an existing identity's
       email -> link the new identity to that user, audit
       identity_linked, log in.
    3. Else the verified email is on the allowlist -> create
       the user + identity, audit account_created, log in.
       The first user ever created (empty users table) gets
       the admin role; that is the seed mechanism for the
       administrator account. Later users are members.
    4. Else audit allowlist_denied and raise AllowlistDenied;
       no account or session is created.

"Log in" = update users.last_login_at, audit login_success,
and create_session(user_id, user_agent, ip) from
app.auth.sessions.

Data access uses the data workstream's app.models / app.db.
Email matching is case-insensitive, mirroring the citext
columns in the schema. Audit rows record authentication
events only, never todo content (DES-22 security checklist).
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select

from app import models
from app.db import get_engine

from . import sessions as session_service

_users = models.User.__table__
_identities = models.Identity.__table__
_allowlist = models.AllowlistEntry.__table__
_audit_log = models.AuditLog.__table__


class AllowlistDenied(Exception):
    """The verified email is not invited (DES-22 step 4)."""


class ResolutionNotImplemented(NotImplementedError):
    """Kept for the provider flows' error handling; the real
    resolve_login below no longer raises it."""


def _now():
    return datetime.now(timezone.utc)


def audit_event(event, user_id=None, provider=None, ip=None,
                user_agent=None):
    """Write one audit_log row. Best-effort by design: an
    audit write must never change the outcome of an auth
    flow, so failures are swallowed and reported by the
    return value (True when the row was written)."""
    try:
        with get_engine().begin() as conn:
            conn.execute(
                _audit_log.insert().values(
                    user_id=user_id,
                    event=event,
                    provider=provider,
                    ip=ip or None,
                    user_agent=user_agent or None,
                    created_at=_now(),
                )
            )
        return True
    except Exception:
        return False


def _insert_identity(conn, user_id, provider, subject, email):
    conn.execute(
        _identities.insert().values(
            id=uuid.uuid4(),
            user_id=user_id,
            provider=provider,
            subject=subject,
            email=email,
            created_at=_now(),
        )
    )


def resolve_login(provider, subject, email, user_agent, ip):
    email_key = email.lower()
    engine = get_engine()

    with engine.connect() as conn:
        identity = conn.execute(
            select(_identities).where(
                _identities.c.provider == provider,
                _identities.c.subject == subject,
            )
        ).mappings().first()
        email_match = None
        allowlisted = False
        if identity is None:
            email_match = conn.execute(
                select(_identities)
                .where(func.lower(_identities.c.email) == email_key)
                .order_by(_identities.c.created_at.asc())
            ).mappings().first()
            if email_match is None:
                allowlisted = conn.execute(
                    select(_allowlist.c.email).where(
                        func.lower(_allowlist.c.email) == email_key
                    )
                ).first() is not None

    if identity is not None:
        user_id = identity["user_id"]
    elif email_match is not None:
        user_id = email_match["user_id"]
        with engine.begin() as conn:
            _insert_identity(conn, user_id, provider, subject, email)
        audit_event(
            "identity_linked", user_id=user_id, provider=provider,
            ip=ip, user_agent=user_agent,
        )
    elif allowlisted:
        user_id = uuid.uuid4()
        with engine.begin() as conn:
            user_count = conn.execute(
                select(func.count()).select_from(_users)
            ).scalar()
            conn.execute(
                _users.insert().values(
                    id=user_id,
                    email=email,
                    display_name=None,
                    role="admin" if user_count == 0 else "member",
                    created_at=_now(),
                    last_login_at=None,
                )
            )
            _insert_identity(conn, user_id, provider, subject, email)
        audit_event(
            "account_created", user_id=user_id, provider=provider,
            ip=ip, user_agent=user_agent,
        )
    else:
        audit_event(
            "allowlist_denied", provider=provider,
            ip=ip, user_agent=user_agent,
        )
        raise AllowlistDenied(
            "email %r is not on the allowlist" % (email,)
        )

    with engine.begin() as conn:
        conn.execute(
            _users.update()
            .where(_users.c.id == user_id)
            .values(last_login_at=_now())
        )
    audit_event(
        "login_success", user_id=user_id, provider=provider,
        ip=ip, user_agent=user_agent,
    )
    token = session_service.create_session(user_id, user_agent, ip)
    return {"user_id": str(user_id), "token": token}
