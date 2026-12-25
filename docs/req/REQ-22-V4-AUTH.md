# REQ-22 — V4: accounts and server-side storage

Requested by Abhi 2026-12-24: a new generation of the app with
sign-in and todos stored server-side, so the list follows the
user across devices instead of living in one browser's
localStorage. Every decision below is Abhi's, made in chat
2026-12-24. Design: DES-22.

## What V4 is

- A separate, account-required app at a new URL (proposed:
  todo4.nanoapp.cc — to be confirmed). V3 at todo.nanoapp.cc
  stays exactly as it is, the local-only version; nothing in
  this REQ changes V3.
- Backend: FastAPI + Postgres, self-hosted on the EliteDesk,
  living in this repo under server/, deployed as its own
  service with its own deploy target.
- The audience is anyone Abhi invites.

## Requirement

Auth — OAuth only, no passwords ever

- Sign-in with Google and GitHub at launch. There is no
  password anywhere in the system: no password column, no
  password storage, no reset flow.
- Google is OIDC: authorization-code flow with PKCE, state and
  nonce, and the ID token verified server-side. GitHub is
  OAuth 2.0; the account email is the verified primary email
  from /user/emails, never the public profile email.
- Identities are keyed by (provider, subject). A second
  provider presenting the same verified email as an existing
  user links to that user's account instead of creating a
  duplicate.
- Signup is allowlist-only: the verified email must be on the
  allowlist before an account is created. The admin (Abhi)
  manages the list.

Sessions

- Server-side session records behind a cookie holding an
  opaque random token; only a hash of the token is stored.
  Cookie is httpOnly, Secure, SameSite=Lax.
- 30-day lifetime, max ~10 live sessions per user (oldest
  evicted), each revocable from a settings view. Logout
  revokes the session server-side, not just in the browser.

Data

- Multi-user from day one: every data row carries a user_id,
  every query is scoped by it, and users carry a role
  (admin/member) with Abhi as admin.
- Tasks, subtasks, projects and UI settings live in Postgres
  with the same fields and behavior as V3 — priority
  (high/med/low), pin and pin order, urgent, due date,
  projects, views — plus soft delete (Trash) so undo/restore
  works.
- Migration is file-based: export the JSON backup from V3,
  import it into V4. The two apps are on different origins, so
  V4 never touches V3's localStorage. Import validates the
  file and enforces the quotas below.

Limits and security (part of the requirement, not extras)

- Rate limits: ~300 requests/min per user on the API; auth
  endpoints ~10 requests/min per IP with backoff/lockout.
- Quotas per user: 10,000 tasks, 200 projects, notes capped
  at 10 KB, titles at 500 chars, request bodies at 64 KB
  (import excepted at 5 MB). List endpoints are paginated.
- The DES-22 security checklist is build-time and verified
  before launch: OAuth hygiene, CSRF on all mutations, strict
  CSP, parameterized queries only, secrets in a systemd
  environment file outside the repo, an audit log of auth
  events only (todo content is never logged), pip-audit in
  CI, and daily Postgres backups copied off the box with a
  tested restore.
- The 18+ disclaimer gate stays in front of V4, ahead of the
  login screen.

## Acceptance

- DES-22 is the build checklist. Each phase ships the usual
  way — branch, PR, preview, Abhi's word — and the security
  checklist is verified item by item before V4 is called
  live. No phase merges on green CI alone.
- Open inputs (do not block the spec, do block the build):
  the allowlist emails, the Google/GitHub OAuth client
  credentials, and confirmation of the final URL. See DES-22.
