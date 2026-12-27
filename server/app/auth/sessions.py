"""Session service (CONTRACTS.md / DES-22 Sessions).

Opaque session tokens: the raw token exists only in the
client's cookie; the database stores its SHA-256 hash. The
per-session CSRF token is derived as HMAC(SESSION_SECRET,
raw session token), so /api/me can return it on any request
without storing it recoverable — only its SHA-256 hash
(csrf_hash) is at rest, and validation compares hashes.
"""
import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta

from sqlalchemy import delete, select, update

from app.config import get_settings

from ._schema import aware, get_engine, sessions, users, utcnow

COOKIE_NAME = "todowiz_session"
SESSION_TTL = timedelta(days=30)
MAX_LIVE_SESSIONS = 10
_LAST_SEEN_INTERVAL = timedelta(hours=1)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def derive_csrf_token(raw_token: str) -> str:
    """The session's CSRF token, derived from the raw session
    token so it can be re-issued by /api/me at any time."""
    secret = get_settings().session_secret.encode("utf-8")
    return hmac.new(
        secret, raw_token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _uid(user_id) -> uuid.UUID:
    return user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))


def create_session(user_id, user_agent, ip) -> str:
    """Create a session for the user and return the raw token
    (the only place the raw token exists server-side)."""
    user_id = _uid(user_id)
    raw_token = secrets.token_urlsafe(32)
    now = utcnow()
    csrf_hash = hash_token(derive_csrf_token(raw_token))
    with get_engine().begin() as conn:
        live = conn.execute(
            select(sessions.c.id, sessions.c.created_at)
            .where(
                sessions.c.user_id == user_id,
                sessions.c.revoked_at.is_(None),
                sessions.c.expires_at > now,
            )
            .order_by(sessions.c.created_at.asc())
        ).all()
        # Creating a session beyond the cap revokes the oldest
        # live ones so at most MAX_LIVE_SESSIONS stay live.
        excess = len(live) - (MAX_LIVE_SESSIONS - 1)
        if excess > 0:
            conn.execute(
                update(sessions)
                .where(
                    sessions.c.id.in_([row.id for row in live[:excess]])
                )
                .values(revoked_at=now)
            )
        conn.execute(
            sessions.insert().values(
                id=uuid.uuid4(),
                user_id=user_id,
                token_hash=hash_token(raw_token),
                csrf_hash=csrf_hash,
                created_at=now,
                last_seen_at=now,
                expires_at=now + SESSION_TTL,
                revoked_at=None,
                user_agent=user_agent,
                ip=ip,
            )
        )
    return raw_token


def get_session(token):
    """The live session row for a raw token, as a dict, or
    None when the token is unknown, revoked, or expired."""
    if not token:
        return None
    now = utcnow()
    with get_engine().begin() as conn:
        row = conn.execute(
            select(sessions).where(
                sessions.c.token_hash == hash_token(token)
            )
        ).mappings().first()
        if row is None:
            return None
        session = dict(row)
        if session["revoked_at"] is not None:
            return None
        if aware(session["expires_at"]) <= now:
            return None
        if now - aware(session["last_seen_at"]) >= _LAST_SEEN_INTERVAL:
            conn.execute(
                update(sessions)
                .where(sessions.c.id == session["id"])
                .values(last_seen_at=now)
            )
            session["last_seen_at"] = now
        return session


def get_session_user(token):
    """The user row for a raw session token, or None."""
    session = get_session(token)
    if session is None:
        return None
    with get_engine().connect() as conn:
        row = conn.execute(
            select(users).where(users.c.id == session["user_id"])
        ).mappings().first()
    return dict(row) if row is not None else None


def revoke_session(session_id) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            update(sessions)
            .where(
                sessions.c.id == _uid(session_id),
                sessions.c.revoked_at.is_(None),
            )
            .values(revoked_at=utcnow())
        )


def revoke_token(token) -> None:
    if not token:
        return
    with get_engine().begin() as conn:
        conn.execute(
            update(sessions)
            .where(
                sessions.c.token_hash == hash_token(token),
                sessions.c.revoked_at.is_(None),
            )
            .values(revoked_at=utcnow())
        )


def verify_csrf(session, csrf_token) -> bool:
    """Constant-time check of a presented CSRF token against
    the session's stored csrf_hash."""
    if not csrf_token or session is None:
        return False
    return hmac.compare_digest(hash_token(csrf_token), session["csrf_hash"])


def set_session_cookie(response, raw_token) -> None:
    response.set_cookie(
        COOKIE_NAME,
        raw_token,
        max_age=int(SESSION_TTL.total_seconds()),
        path="/",
        httponly=True,
        secure=True,
        samesite="lax",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(
        COOKIE_NAME, path="/", httponly=True, secure=True, samesite="lax"
    )


# Kept for callers that prefer explicit cleanup of dead rows;
# not used by the request path.
def purge_expired() -> int:
    with get_engine().begin() as conn:
        result = conn.execute(
            delete(sessions).where(sessions.c.expires_at <= utcnow())
        )
        return result.rowcount or 0
