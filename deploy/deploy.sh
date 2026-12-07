#!/usr/bin/env bash
# Install or update Facility DSR on the Azure VM. Safe to run again after every `git pull`.
#   cd ~/finance_management_calendar/finance_management_calendar && bash deploy/deploy.sh
# What it does: virtualenv (backend/venv) + packages, frontend build (only if Node.js is installed, otherwise
# the committed frontend/dist is used), database check, then restarts the neofacility service if installed.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE=neofacility
VENV="$APP_DIR/backend/venv"
cd "$APP_DIR"

say() { printf '\n==> %s\n' "$*"; }

# ---- settings --------------------------------------------------------------
if [ ! -f backend/.env ]; then
    cp deploy/env.production.example backend/.env
    chmod 600 backend/.env
    say "Created backend/.env from the template."
    echo "    Edit it now (SECRET_KEY, DB_PASSWORD, ADMIN_PASSWORD), then run this script again."
    exit 1
fi
sed -i 's/\r$//' backend/.env
if grep -q 'CHANGE-ME' backend/.env; then
    echo "backend/.env still contains CHANGE-ME values - fill them in first." >&2
    exit 1
fi
chmod 600 backend/.env

DATA_DIR="$(grep -E '^DATA_DIR=' backend/.env | cut -d= -f2- || true)"
if [ -n "$DATA_DIR" ]; then mkdir -p "$DATA_DIR"; fi
PORT="$(grep -E '^PORT=' backend/.env | cut -d= -f2- || true)"
PORT="${PORT:-8020}"

# ---- Python ------------------------------------------------------------------
say "Python packages"
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install --quiet --upgrade pip wheel
"$VENV/bin/pip" install --quiet -r backend/requirements.txt

# ---- Frontend ----------------------------------------------------------------
# frontend/dist is committed to git, so Node.js is not needed here. Set BUILD_FRONTEND=1 to rebuild on the
# server (needs Node.js 20.19+).
if [ "${BUILD_FRONTEND:-0}" = "1" ]; then
    say "Building frontend"
    (cd frontend && npm ci --no-audit --no-fund && npm run build)
fi
if [ ! -f frontend/dist/index.html ]; then
    echo "frontend/dist/index.html is missing: run 'npm run build' in frontend/ on your PC, commit and push." >&2
    exit 1
fi

# ---- Database ----------------------------------------------------------------
say "Database check (creates missing tables / columns, nothing is dropped)"
(cd backend && "$VENV/bin/python" manage.py db-check)

# ---- Restart -----------------------------------------------------------------
if [ -f "/etc/systemd/system/$SERVICE.service" ]; then
    say "Restarting $SERVICE"
    sudo systemctl restart "$SERVICE"
    sleep 3
    sudo systemctl --no-pager --lines=15 status "$SERVICE" || true
    if curl -fsS -o /dev/null "http://127.0.0.1:${PORT}/"; then
        say "OK - app answers on 127.0.0.1:${PORT}"
    else
        echo "App did not answer on 127.0.0.1:${PORT}. See: journalctl -u $SERVICE -n 100" >&2
        exit 1
    fi
else
    say "Service not installed yet - see deploy/README.md, step 5."
fi
