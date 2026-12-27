# Phase A frozen contracts

Frozen at Wave 0 from DES-22. Changes go through the
coordinator only; workstreams build to these contracts, not
to each other's in-progress code.

## Environment variables

- DATABASE_URL — Postgres DSN for the todowiz database.
- GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET — Google OAuth
  client ("TodoWiz server").
- GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET — GitHub OAuth app.
- SESSION_SECRET — reserved for future signed values;
  session tokens themselves are opaque (hash at rest).
- BASE_URL — https://todowiz.nanoapp.cc unless overridden.

Subagents use dummy values. Real values exist only in the
host EnvironmentFile.

## Module map and ownership

- app/main.py — coordinator. Creates the FastAPI app, mounts
  routers. Workstreams export routers; they do not edit
  main.py.
- app/config.py — coordinator. Settings from environment.
- app/auth/ — auth workstream: deps.py, sessions, google,
  github, resolution, login routes.
- app/api/ — data workstream: projects, tasks, subtasks,
  settings, sessions_api, admin routers.
- app/models.py, app/db.py, migrations/ — data workstream.
- static/ — frontend workstream.

## Auth interface (consumed by app/api/)

- `app.auth.deps.require_user` — FastAPI dependency returning
  the authenticated user's row; raises 401 when no live
  session cookie is present.
- `app.auth.deps.require_admin` — same, plus role check
  (403 when not admin).
- `app.auth.deps.require_csrf` — dependency for non-GET /api
  routes; validates the X-CSRF-Token header against the
  session's csrf_hash.
- Session service (app.auth.sessions):
  - create_session(user_id, user_agent, ip) -> raw token
    (stored as SHA-256 hash; cookie todowiz_session).
  - get_session_user(token) -> user row or None (checks
    revoked_at / expires_at; touches last_seen_at at most
    hourly).
  - revoke_session(session_id) / revoke_token(token).
- GET /api/me returns the user, identities, role, and the
  session's CSRF token (frontend keeps it in memory only).

## API conventions

- All /api routes require a live session; all non-GET /api
  routes additionally require CSRF.
- Errors are JSON: {"error": "<stable_code>", "detail": ...}.
- Pagination: limit/offset, default 100, max 500.
- PATCH /api/tasks/{id} carries the client's base version; a
  mismatch returns 409 with the current row.
- Paths and payloads are exactly as listed in DES-22
  (API surface). The data model is exactly as in DES-22
  (Data model); the frontend state shape mirrors V3.

## Schema

Per DES-22: users, identities, allowlist, sessions, projects,
tasks, subtasks, user_settings, audit_log. Conventions:
uuid PKs default gen_random_uuid(), timestamptz everywhere,
user_id indexed on every data table, citext emails.

## Pinned during integration (Wave 2–3 rulings)

- Reorder payloads (tasks and subtasks) carry the ordered
  id list under the key "ids"; extra keys are ignored.
- A version conflict returns 409 {"error":
  "version_conflict", "detail": ..., "task": <current row>}.
- A duplicate-resource create returns 409 with error code
  "conflict" (e.g. an allowlist email that is already
  present).
- PUT /api/settings replaces the stored object (the client
  sends the full persisted state on every write); this
  supersedes the "merge" wording in DES-22's API surface.
