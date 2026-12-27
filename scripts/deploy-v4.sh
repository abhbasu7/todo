#!/usr/bin/env bash
# Deploy TodoWiz (V4): the EliteDesk clone at ~/todo-v4-app
# pulls main, installs server deps, applies migrations,
# restarts the todo-v4 service, and must pass the health gate.
set -euo pipefail

# The runner is a system service with no login session:
# systemctl --user needs the runtime dir pointed out
# explicitly (linger keeps it alive).
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

APP_DIR=/home/ab/todo-v4-app
SERVICE=todo-v4
HEALTH_URL=http://127.0.0.1:8085/healthz
ENV_FILE=/home/ab/todo-v4/env

cd "$APP_DIR"
git fetch origin main
git reset --hard origin/main

cd server
if [ ! -d .venv ]; then python3 -m venv .venv; fi
.venv/bin/pip install -q -r requirements.txt
set -a; . "$ENV_FILE"; set +a
.venv/bin/alembic upgrade head

systemctl --user restart "$SERVICE"

for i in $(seq 1 15); do
  if curl -sf "$HEALTH_URL" | grep -q '"status": *"ok"'; then
    echo "deploy OK: $(git -C "$APP_DIR" log -1 --oneline)"
    exit 0
  fi
  sleep 2
done
echo "deploy FAILED health check: $SERVICE" >&2
systemctl --user status "$SERVICE" --no-pager | tail -20 >&2
exit 1
