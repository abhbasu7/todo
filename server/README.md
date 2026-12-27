# TodoWiz server (V4)

FastAPI + Postgres backend for TodoWiz, per REQ-22 / DES-22.
Layout:

- `app/` — FastAPI application (main, config; auth/ and api/
  packages owned by the auth and data workstreams).
- `migrations/` — Alembic migrations (data workstream).
- `tests/` — pytest API tests.
- `static/` — the V4 frontend, served by FastAPI (frontend
  workstream).
- `CONTRACTS.md` — the frozen cross-workstream contracts.

Run locally:

    pip install -r requirements.txt
    uvicorn app.main:app --port 8085

Configuration comes from the environment; see CONTRACTS.md
for the variable names. Secrets live only in the systemd
EnvironmentFile on the host, never in this repository.
