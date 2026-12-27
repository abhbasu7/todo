# REQ-22 — V4: accounts and server-side storage

This requirement defines a new generation of the application
with sign-in and server-side storage of todos, enabling the
list to follow the user across devices instead of residing in
a single browser's localStorage. The decisions recorded below
were approved on 2026-12-24. Design: DES-22.

## What V4 is

- A separate, account-required app, named TodoWiz, at
  todowiz.nanoapp.cc (URL confirmed 2026-12-25). V3 at
  todo.nanoapp.cc
  remains unchanged as the local-only version; nothing in
  this REQ changes V3.
- Backend: FastAPI + Postgres, self-hosted on the EliteDesk,
  located in this repository under server/, deployed as a
  separate service with a separate deploy target.
- Access is limited to users invited by the administrator.

## Requirement

Authentication — OAuth only; passwords are not used

- Sign-in is provided by Google and GitHub at launch.
  The OAuth consent screens present the application name
  TodoWiz.
  Passwords are not used anywhere in the system: there is no
  password column, password storage, or password reset flow.
- Google is OIDC: authorization-code flow with PKCE, state and
  nonce, and the ID token verified server-side. GitHub is
  OAuth 2.0; the account email is the verified primary email
  from /user/emails, never the public profile email.
- Identities are keyed by (provider, subject). A second
  provider presenting the same verified email as an existing
  user links to that user's account instead of creating a
  duplicate.
- Signup is allowlist-only: the verified email must be on the
  allowlist before an account is created. The administrator
  manages the list.

Sessions

- Server-side session records behind a cookie holding an
  opaque random token; only a hash of the token is stored.
  Cookie is httpOnly, Secure, SameSite=Lax.
- 30-day lifetime, max ~10 live sessions per user (oldest
  evicted), each revocable from a settings view. Logout
  revokes the session server-side rather than only clearing
  it in the browser.

Data

- Multi-user support is included from the initial release:
  every data row carries a user_id,
  every query is scoped by it, and users carry a role
  ('admin' | 'member'); the initial user is assigned the
  'admin' role.
- Tasks, subtasks, projects and UI settings live in Postgres
  with the same fields and behavior as V3 — priority
  (high/med/low), pin and pin order, urgent, due date,
  projects, views — plus soft delete (Trash) to support undo
  and restore operations.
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
  environment file outside the repository, an audit log of
  authentication events only (todo content is never logged),
  pip-audit in CI, and daily Postgres backups copied to an
  off-host location with a tested restore.
- The 18+ disclaimer gate is presented before access to V4
  and ahead of the login screen.

## Acceptance

- DES-22 is the build checklist. Each phase follows the
  established release process — branch, pull request, preview,
  and administrator approval — and the security checklist is
  verified item by item before V4 is designated live. No phase
  is merged solely on the basis of successful CI.
- Open input: the Google/GitHub OAuth client credentials
  (TBD) do not block the specification but do block the
  build. The allowlist is not an open input: at deployment
  the initial allowlist is seeded with exactly one entry,
  the administrator's email address. The address itself is
  deployment data, recorded in the database and not in
  this specification. Additional entries are provided
  later and added by the administrator through the
  allowlist administration function. See DES-22.
