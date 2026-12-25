# DES-22 — V4 accounts and server storage implementation

This document implements REQ-22 and records the approved
design decisions dated 2026-12-24. It serves as the build
checklist. No implementation code exists at this stage.
Details derived from the live V3 implementation are
identified explicitly.

## Layout and deployment shape

- The application is presented to users under the name
  TodoWiz; this is the name shown on the OAuth consent
  screens. The implementation uses the same repository and
  adds a new top-level `server/` directory:
  - `server/app/` — FastAPI app (main, auth, api, models, db).
  - `server/migrations/` — Alembic migrations.
  - `server/requirements.txt` — pinned deps (fastapi, uvicorn,
    sqlalchemy, psycopg, alembic, authlib, httpx).
  - `server/tests/` — pytest API tests.
  - `server/static/` — the V4 frontend, served by FastAPI from
    the same origin, avoiding CORS and cross-origin cookie
    restrictions.
- New systemd user service `todo-v4` on the EliteDesk running
  uvicorn on a local port (proposed 8085; 8082 is V3 prod,
  8084 is the preview slot), and a new Cloudflare Tunnel
  hostname for todowiz.nanoapp.cc (confirmed 2026-12-25).
- Deploy: a separate `deploy-v4` job in the existing Deploy
  workflow syncs `server/` to `~/todo-v4` on the EliteDesk and
  restarts the service. V3's deploy target and service are
  untouched.
- Configuration and secrets (DATABASE_URL, both OAuth client
  id/secret pairs, session secret) are stored in a systemd
  EnvironmentFile outside the repository, mode 600. Secret
  values must not be committed to the repository.

## Data model (Postgres)

Conventions: `id uuid primary key default gen_random_uuid()`;
all timestamps use `timestamptz`; every data table carries
`user_id` with an index, and all queries are scoped by it.

- users — email (citext, unique; the verified email of the
  first identity), display_name, role ('admin' | 'member'),
  created_at, last_login_at.
- identities — user_id FK, provider ('google' | 'github'),
  subject (Google `sub` / GitHub user id), email (verified
  email seen at link time), created_at.
  Unique (provider, subject); index on email for linking.
- allowlist — email (citext, PK), added_by FK users, note,
  created_at. Managed by the administrator only.
- sessions — user_id FK, token_hash (SHA-256 hex of the
  cookie token, unique), csrf_hash, created_at, last_seen_at,
  expires_at, revoked_at (null = live), user_agent, ip.
- projects — user_id FK, name (200 chars), position,
  created_at, updated_at, deleted_at. Project deletion
  reassigns its tasks to Inbox (project_id = null), as in V3.
- tasks — user_id FK, project_id FK null (= Inbox), title
  (500 chars), notes (text; 10 KB enforced in the API), due
  (date, null), priority ('high' | 'med' | 'low'), pinned
  (bool), pin_seq (bigint, 0 when unpinned), urgent (bool),
  done (bool), done_at (null), position (double precision —
  manual sort order), version (int, starts 1), created_at,
  updated_at, deleted_at (null = live; set = in Trash).
- subtasks — task_id FK (cascade), user_id FK (denormalized
  so authorization scoping does not require a join), title
  (500 chars), done, priority, position, created_at,
  updated_at.
- user_settings — user_id PK FK, settings (jsonb), updated_at.
  Contains the same state persisted by V3: dark, viewMode,
  projectScope, listW, detailCollapsed, controlsCollapsed,
  disclaimerAcceptedAt. (V3 does not persist filter, query or
  sortMode — those stay per-tab client state in V4 too.)
- audit_log — id bigserial, user_id FK null, event
  (account_created, identity_linked, login_success,
  login_failure, allowlist_denied, logout, session_revoked,
  allowlist_added, allowlist_removed), provider, ip,
  user_agent, created_at. Auth events only — never task
  titles, notes, or any todo content.

Constraints derived from the live V3 implementation:

- V3 manual sort order is the array order of state.tasks
  (drag = splice); no position field exists currently. V4
  defines the value explicitly as `position`, assigned
  sparsely (index x 1024) on import so inserts fit between
  neighbouring records.
- V3 subtasks have no ids — they are array items identified
  by index. V4 gives each subtask a uuid at import.
- V3 records neither a completion time nor an updated_at
  value. done_at is null for imported tasks and is set by
  the server from Phase A onward; version and updated_at are
  initialized at import.
- pin_seq comes from REQ-20 (PR #11, still open). If PR #11
  merges before V4 import ships, import reads pinSeq from
  the file directly. If not, import backfills pin_seq so the
  pinned group maintains the order currently rendered by V3
  (pinned tasks in current list order receive descending
  pin_seq).
  In both cases, the pinned group does not visibly reshuffle.
- The synchronization rule is intentionally limited in scope:
  PATCH carries the client's base version; a mismatch returns
  409 with the current row, and the client re-applies its edit
  on top of that row (last write wins). version and updated_at
  guard against silently overwriting a newer row; they do not
  provide a merge interface.

## API surface

All `/api` routes require a live session cookie; all
mutations additionally require the CSRF header (below).
Errors are JSON with a stable `error` code.

Auth (browser redirects, not JSON):
- GET /login — login page (both provider buttons), behind
  the disclaimer gate.
- GET /auth/google/login, GET /auth/google/callback
- GET /auth/github/login, GET /auth/github/callback
- POST /auth/logout — revokes the session server-side.

JSON API:
- GET /api/me — user, identities, role, and the session's
  CSRF token (retained in memory by the frontend and not
  persisted).
- GET /api/sessions — the user's live sessions (device,
  last seen, current flag). DELETE /api/sessions/{id}
  revokes the specified session.
- GET /api/projects — POST /api/projects —
  PATCH /api/projects/{id} — DELETE /api/projects/{id}
  (soft; tasks rehomed to Inbox).
- GET /api/tasks — paginated; the frontend loads tasks
  through pagination and then applies incremental updates
  from CRUD responses.
  GET /api/tasks?trash=1 lists the Trash.
- POST /api/tasks — GET /api/tasks/{id} —
  PATCH /api/tasks/{id} — DELETE /api/tasks/{id} (soft).
  POST /api/tasks/{id}/restore; DELETE
  /api/tasks/{id}/permanent (Trash only).
- POST /api/tasks/reorder — one ordered id list per drag,
  for tasks in a scope or subtasks in a task; rewrites
  position values in one transaction.
- POST /api/tasks/{id}/subtasks — PATCH /api/subtasks/{id}
  — DELETE /api/subtasks/{id}.
- GET /api/settings — PUT /api/settings (jsonb merge).
- GET /api/export — the same JSON shape as a V3 backup
  (whole state object), so exports round-trip both ways.
- POST /api/import — a V3 (or V4) backup file; see
  Migration.
- Administrator only: GET /api/admin/allowlist,
  POST /api/admin/allowlist, DELETE
  /api/admin/allowlist/{email}.
- GET /healthz — unauthenticated, returns no data beyond ok.

## Auth flows

Google (OIDC):
- Authorization-code flow with PKCE (S256), state and nonce,
  via authlib, without custom token handling.
- Callback: exchange code, then verify the ID token against
  Google's JWKS — signature, iss (accounts.google.com),
  aud (the configured client ID), exp. The email and
  email_verified values are obtained from the token;
  email_verified must be true.
- The following redirect URI must be registered without
  modification:
  https://todowiz.nanoapp.cc/auth/google/callback.

GitHub (OAuth 2.0):
- Authorization-code flow with state (GitHub has no PKCE or
  ID token). Scope: read:user user:email.
- Callback: exchange code, GET /user for the subject id,
  GET /user/emails and take the entry with primary=true and
  verified=true. No such entry = sign-in refused.
- Redirect URI: https://todowiz.nanoapp.cc/auth/github/callback.

Account resolution (both providers, at callback):
1. (provider, subject) known → log that user in.
2. Else, if the verified email matches an existing identity's
   email → link the new identity to that user, log in,
   audit identity_linked.
3. Else, if the verified email is on the allowlist → create
   the user + identity, audit account_created, log in.
4. Else → refuse the request, audit allowlist_denied, and
   display a generic "not invited" page. No account or session
   is created.

## Sessions

- Token: 32 random bytes (secrets.token_urlsafe), cookie
  name todowiz_session, Path=/, httpOnly, Secure,
  SameSite=Lax. Only its SHA-256 hash is stored.
- Record created at login with created_at, last_seen_at,
  expires_at = created + 30 days. last_seen_at updates at
  most once per hour per request path, avoiding a database
  write for each request.
- Max ~10 live sessions per user: creating an 11th revokes
  the oldest live one.
- Logout sets revoked_at. The settings view lists live
  sessions and permits any listed session to be revoked
  (Phase B UI; the API is delivered in Phase A).
- CSRF: each session has a CSRF token, returned by /api/me;
  the frontend sends it as X-CSRF-Token on every non-GET
  /api request; the server compares its hash to the session
  record. SameSite=Lax provides defense in depth and is not
  the sole CSRF control.

## Limits

| Limit | Value | Enforcement |
| --- | --- | --- |
| API rate | 300 req/min per user | in-process token bucket; 429 + Retry-After |
| Auth endpoints | 10 req/min per IP | token bucket on /auth/* and /login |
| Auth lockout | 5 consecutive failures → 15 min | per IP; failures = bad callback, unverified email, allowlist denial |
| Tasks per user | 10,000 (incl. Trash) | checked on create and import |
| Projects per user | 200 | checked on create and import |
| Title | 500 chars (tasks, subtasks) | API validation |
| Project name | 200 chars | API validation |
| Notes | 10 KB per task | API validation |
| Request body | 64 KB JSON | middleware cap |
| Import body | 5 MB | import endpoint only |
| Pagination | default 100, max 500 | limit/offset on list endpoints |
| Sessions | 30-day life, max ~10 live | oldest evicted at login |

The rate limiter is in-process (single uvicorn worker) and
resets on restart. This behavior is acceptable at the
specified scale. The limiter must not be represented as a
distributed limiter.

## Security checklist (verified before launch)

- [ ] OAuth hygiene per Auth flows: PKCE + state + nonce
      (Google), state (GitHub), exact redirect-URI match,
      ID token verified (iss/aud/exp/signature) via authlib.
- [ ] Allowlist enforced at callback, before any user row
      exists; denials audit-logged.
- [ ] CSRF token on all mutations; session cookie httpOnly,
      Secure, SameSite=Lax; only token hashes at rest.
- [ ] Strict CSP: default-src 'self'; script-src 'self';
      style-src 'self'; img-src 'self' data:; connect-src
      'self'; frame-ancestors 'none'; base-uri 'self'. Plus
      X-Content-Type-Options: nosniff and Referrer-Policy:
      no-referrer. The V4 frontend ships its JS as app.js
      and CSS as app.css (no inline script or style blocks)
      so this CSP requires no unsafe-inline directive. The V3
      markup supports this approach: addEventListener is used
      throughout, with no inline handlers to replace; the two
      inline style attributes
      (progress-bar width, header version span) become
      classes/CSS variables in the fork.
- [ ] Parameterized queries only (SQLAlchemy bound
      parameters); no string-built SQL anywhere.
- [ ] Secrets are stored only in the systemd EnvironmentFile;
      the repository remains free of secrets, and existing CI
      secret scanning remains enabled.
- [ ] Audit log contains authentication events only;
      application logs
      record paths and ids, never titles or notes.
- [ ] pip-audit runs in CI on server/requirements.txt;
      CodeQL extended to server/ (Python); pytest API tests
      run against a throwaway Postgres in CI.
- [ ] Daily pg_dump of the V4 database, copied to an off-host
      location using the established EliteDesk backup route,
      with 14-day retention; a restore is performed and
      verified before launch, then re-tested quarterly.
- [ ] The 18+ disclaimer gate renders before the login
      screen; acceptance is stored in a first-party cookie
      pre-auth and in user_settings after sign-in.
- [ ] No passwords: no password column, no reset flow, no
      basic-auth fallback anywhere in the service.

## Frontend changes

- The V4 frontend is a fork of the V3 UI in server/static/.
  Local mode is removed, and task data is not stored in
  localStorage. load()/save()
  are replaced by a small API client; the in-memory state
  shape remains identical, so render() and the handlers
  require minimal change.
- index.html links app.css and app.js instead of carrying
  inline <style>/<script>; sw.js uses a dedicated cache line
  (todo-v4-1 …), caching the shell only.
- Offline in Phase A is a read-only snapshot: the service
  worker also caches the last good GET /api/tasks response;
  offline, the app renders it with an "offline — read-only"
  banner and disables mutations. No offline writes until
  Phase C.
- The disclaimer gate markup/CSS carry over from V3.

## Migration (V3 → V4)

- The user exports from V3 (todo-backup-<date>.json — the
  whole state object) and imports it in V4. Different
  origins mean no direct storage access; the file serves as
  the transfer mechanism, consistent with transfers between
  V3 origins.
- Import validates before writing anything: JSON shape
  (tasks array present), per-field normalization mirroring
  V3's normalize() (defaults for notes/due/priority, boolean
  coercion for pinned/urgent/done), then a quota check. If
  the file would push the account over any quota, the whole
  import is rejected with the counts and nothing is written.
- Mapping: project old ids → new uuids first (the map is
  retained for the task pass); task old ids → new uuids;
  subtasks receive fresh uuids; position is derived from
  array order (see Data model); pin_seq follows the REQ-20
  note above; done_at is null.
- User-interface preferences in the file (dark, viewMode,
  listW, collapses)
  seed user_settings; projectScope is remapped through the
  project map and falls back to 'all'.
- Unlike V3's replace-import, V4 import appends. The
  interface states this behavior explicitly, displays the
  counts before confirmation, and warns that importing the
  same file twice will duplicate the list.

## Phasing

- Phase A — backend, both providers, sessions + CSRF, the
  full tasks/projects/subtasks/settings API, frontend data
  swap, rate limits and quotas, audit log, CI extended.
  The phase is deployed to a preview slot for administrator
  testing, consistent with the established release process.
- Phase B — V3 import endpoint + UI, sessions settings UI
  (list/revoke), allowlist admin UI, export.
- Phase C — Web Push reminders (the server provides the
  infrastructure required for Reminders Tier 2) and the
  offline write queue.

## Open inputs

- Allowlist seeding — decided. The initial allowlist is
  seeded with exactly one entry, the administrator's email
  address, at deployment time. The address itself is
  deployment data, recorded in the database and not in
  this specification. The allowlist is not a blocking
  input for the Phase A build. Additional entries are
  provided later and added by the administrator through
  the allowlist administration function (see API surface).
- OAuth client credentials — TBD. A Google Cloud OAuth
  client and a GitHub OAuth app must be provisioned under
  administrator-controlled accounts, using the exact redirect
  URIs specified above. Secret values are stored in the
  systemd EnvironmentFile and must not be stored in the
  repository or transmitted through chat.

## Follow-through

- This pull request contains documentation only: no code, no
  sw.js change, and no change to V3. The next step after
  administrator approval of this specification is creation of
  a Phase A branch from main.
