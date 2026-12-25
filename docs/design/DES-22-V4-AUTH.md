# DES-22 — V4 accounts and server storage implementation

Implements REQ-22. Decisions are Abhi's (2026-12-24); this doc
is the build checklist for them. Docs only — no code exists
yet. Where the live V3 code forced a detail, it is called out.

## Layout and deployment shape

- Same repo, new top-level `server/` directory:
  - `server/app/` — FastAPI app (main, auth, api, models, db).
  - `server/migrations/` — Alembic migrations.
  - `server/requirements.txt` — pinned deps (fastapi, uvicorn,
    sqlalchemy, psycopg, alembic, authlib, httpx).
  - `server/tests/` — pytest API tests.
  - `server/static/` — the V4 frontend, served by FastAPI from
    the same origin (no CORS, cookies just work).
- New systemd user service `todo-v4` on the EliteDesk running
  uvicorn on a local port (proposed 8085; 8082 is V3 prod,
  8084 is the preview slot), and a new Cloudflare Tunnel
  hostname for the V4 URL (proposed todo4.nanoapp.cc, TBD).
- Deploy: a separate `deploy-v4` job in the existing Deploy
  workflow syncs `server/` to `~/todo-v4` on the box and
  restarts the service. V3's deploy target and service are
  untouched.
- Config and secrets (DATABASE_URL, both OAuth client
  id/secret pairs, session secret) live in a systemd
  EnvironmentFile outside the repo, mode 600. Nothing secret
  is ever committed.

## Data model (Postgres)

Conventions: `id uuid primary key default gen_random_uuid()`,
`timestamptz` everywhere, every data table carries `user_id`
with an index, and all queries are scoped by it.

- users — email (citext, unique; the verified email of the
  first identity), display_name, role ('admin' | 'member'),
  created_at, last_login_at.
- identities — user_id FK, provider ('google' | 'github'),
  subject (Google `sub` / GitHub user id), email (verified
  email seen at link time), created_at.
  Unique (provider, subject); index on email for linking.
- allowlist — email (citext, PK), added_by FK users, note,
  created_at. Managed by the admin only.
- sessions — user_id FK, token_hash (SHA-256 hex of the
  cookie token, unique), csrf_hash, created_at, last_seen_at,
  expires_at, revoked_at (null = live), user_agent, ip.
- projects — user_id FK, name (200 chars), position,
  created_at, updated_at, deleted_at. Deleting a project
  rehomes its tasks to Inbox (project_id = null), as in V3.
- tasks — user_id FK, project_id FK null (= Inbox), title
  (500 chars), notes (text; 10 KB enforced in the API), due
  (date, null), priority ('high' | 'med' | 'low'), pinned
  (bool), pin_seq (bigint, 0 when unpinned), urgent (bool),
  done (bool), done_at (null), position (double precision —
  manual sort order), version (int, starts 1), created_at,
  updated_at, deleted_at (null = live; set = in Trash).
- subtasks — task_id FK (cascade), user_id FK (denormalized
  so scoping never needs a join), title (500 chars), done,
  priority, position, created_at, updated_at.
- user_settings — user_id PK FK, settings (jsonb), updated_at.
  Holds exactly what V3 persists in state: dark, viewMode,
  projectScope, listW, detailCollapsed, controlsCollapsed,
  disclaimerAcceptedAt. (V3 does not persist filter, query or
  sortMode — those stay per-tab client state in V4 too.)
- audit_log — id bigserial, user_id FK null, event
  (account_created, identity_linked, login_success,
  login_failure, allowlist_denied, logout, session_revoked,
  allowlist_added, allowlist_removed), provider, ip,
  user_agent, created_at. Auth events only — never task
  titles, notes, or any todo content.

Notes forced by the live V3 code:

- V3 manual sort order is the array order of state.tasks
  (drag = splice); there is no position field today. V4 makes
  it explicit: `position`, assigned sparsely (index x 1024)
  on import so inserts fit between neighbours.
- V3 subtasks have no ids — they are array items identified
  by index. V4 gives each subtask a uuid at import.
- V3 records no completion time and no updated_at. done_at
  is null for imported tasks and set by the server from
  Phase A onward; version/updated_at start at import.
- pin_seq comes from REQ-20 (PR #11, still open). If PR #11
  merges before V4 import ships, import reads pinSeq from
  the file directly. If not, import backfills pin_seq so the
  pinned group keeps the order V3 renders today (pinned
  tasks in current list order get descending pin_seq).
  Either way the pinned group does not visibly reshuffle.
- Sync rule is deliberately simple: PATCH carries the
  client's base version; a mismatch returns 409 with the
  current row, and the client re-applies its edit on top
  (last write wins). version + updated_at are the guard
  against silently overwriting a newer row, not a merge UI.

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
  CSRF token (kept in memory by the frontend, never stored).
- GET /api/sessions — the user's live sessions (device,
  last seen, current flag). DELETE /api/sessions/{id}
  revokes one.
- GET /api/projects — POST /api/projects —
  PATCH /api/projects/{id} — DELETE /api/projects/{id}
  (soft; tasks rehomed to Inbox).
- GET /api/tasks — paginated; the frontend pages through on
  load and then works incrementally from CRUD responses.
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
- Admin only: GET /api/admin/allowlist,
  POST /api/admin/allowlist, DELETE
  /api/admin/allowlist/{email}.
- GET /healthz — unauthenticated, returns no data beyond ok.

## Auth flows

Google (OIDC):
- Authorization-code flow with PKCE (S256), state and nonce,
  via authlib — no hand-rolled token handling.
- Callback: exchange code, then verify the ID token against
  Google's JWKS — signature, iss (accounts.google.com),
  aud (our client id), exp. Take email + email_verified from
  the token; require email_verified.
- Redirect URIs registered exactly:
  https://todo4.nanoapp.cc/auth/google/callback (host TBD
  with the URL).

GitHub (OAuth 2.0):
- Authorization-code flow with state (GitHub has no PKCE or
  ID token). Scope: read:user user:email.
- Callback: exchange code, GET /user for the subject id,
  GET /user/emails and take the entry with primary=true and
  verified=true. No such entry = sign-in refused.
- Redirect URI: https://todo4.nanoapp.cc/auth/github/callback.

Account resolution (both providers, at callback):
1. (provider, subject) known → log that user in.
2. Else, if the verified email matches an existing identity's
   email → link the new identity to that user, log in,
   audit identity_linked.
3. Else, if the verified email is on the allowlist → create
   the user + identity, audit account_created, log in.
4. Else → refuse, audit allowlist_denied, show a plain
   "not invited" page. No account, no session.

## Sessions

- Token: 32 random bytes (secrets.token_urlsafe), cookie
  name todo4_session, Path=/, httpOnly, Secure,
  SameSite=Lax. Only its SHA-256 hash is stored.
- Record created at login with created_at, last_seen_at,
  expires_at = created + 30 days. last_seen_at updates at
  most once per hour per request path (no write per call).
- Max ~10 live sessions per user: creating an 11th revokes
  the oldest live one.
- Logout sets revoked_at. The settings view lists live
  sessions and revokes any of them (Phase B UI; the API
  lands in Phase A).
- CSRF: each session has a CSRF token, returned by /api/me;
  the frontend sends it as X-CSRF-Token on every non-GET
  /api request; the server compares its hash to the session
  record. SameSite=Lax is the second layer, not the only one.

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
resets on restart; acceptable at this scale and noted so
nobody mistakes it for a distributed limiter.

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
      so this CSP needs no unsafe-inline. V3's markup helps:
      it uses addEventListener throughout — no inline
      handlers to unwind; the two inline style attributes
      (progress-bar width, header version span) become
      classes/CSS variables in the fork.
- [ ] Parameterized queries only (SQLAlchemy bound
      parameters); no string-built SQL anywhere.
- [ ] Secrets only in the systemd EnvironmentFile; repo
      stays secret-free (existing CI secret scanning stays
      on).
- [ ] Audit log holds auth events only; application logs
      record paths and ids, never titles or notes.
- [ ] pip-audit runs in CI on server/requirements.txt;
      CodeQL extended to server/ (Python); pytest API tests
      run against a throwaway Postgres in CI.
- [ ] Daily pg_dump of the V4 database, copied off the box
      (same route as the other EliteDesk backups), 14-day
      retention; a restore is performed and verified before
      launch, then re-tested quarterly.
- [ ] The 18+ disclaimer gate renders before the login
      screen; acceptance is kept in a first-party cookie
      pre-auth and in user_settings after sign-in.
- [ ] No passwords: no password column, no reset flow, no
      basic-auth fallback anywhere in the service.

## Frontend changes

- Fork of the V3 UI into server/static/. Local mode is
  removed: no localStorage task data at all. load()/save()
  are replaced by a small API client; the in-memory state
  shape stays identical, so render() and the handlers
  barely change.
- index.html links app.css and app.js instead of carrying
  inline <style>/<script>; sw.js gets its own cache line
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
  origins mean no direct storage access; the file is the
  bridge, as it already is between V3 origins.
- Import validates before writing anything: JSON shape
  (tasks array present), per-field normalization mirroring
  V3's normalize() (defaults for notes/due/priority, boolean
  coercion for pinned/urgent/done), then a quota check. If
  the file would push the account over any quota, the whole
  import is rejected with the counts and nothing is written.
- Mapping: project old ids → new uuids first (map kept for
  the task pass); task old ids → new uuids; subtasks get
  fresh uuids; position from array order (see Data model);
  pin_seq per the REQ-20 note above; done_at null.
- UI prefs in the file (dark, viewMode, listW, collapses)
  seed user_settings; projectScope is remapped through the
  project map and falls back to 'all'.
- Unlike V3's replace-import, V4 import appends. The UI
  says so, with counts, before confirming — importing the
  same file twice duplicates the list, and the dialog
  warns about exactly that.

## Phasing

- Phase A — backend, both providers, sessions + CSRF, the
  full tasks/projects/subtasks/settings API, frontend data
  swap, rate limits and quotas, audit log, CI extended.
  Ships to a preview slot for Abhi's testing like every
  other feature.
- Phase B — V3 import endpoint + UI, sessions settings UI
  (list/revoke), allowlist admin UI, export.
- Phase C — Web Push reminders (this server is what
  Reminders Tier 2 was waiting on) and the offline write
  queue.

## Open inputs

- Allowlist emails — TBD, Abhi to supply. The build does not
  start account creation without them; the admin's own email
  seeds the first allowlist row at deploy time.
- OAuth client credentials — TBD. A Google Cloud OAuth
  client and a GitHub OAuth app under Abhi's accounts, with
  the exact redirect URIs above; secrets land in the
  systemd EnvironmentFile, never in the repo or chat.
- Final URL — todo4.nanoapp.cc is proposed, not confirmed.
  The tunnel hostname, both redirect URIs, and the cookie
  name follow from it.

## Follow-through

- This PR is docs only: no code, no sw.js change, V3
  untouched. Next step after Abhi approves the spec is a
  Phase A branch off main.
