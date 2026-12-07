#!/usr/bin/env bash
# Install or update Facility DSR on the Linux server. Safe to run again after every code upload.
#   bash deploy/deploy.sh
# What it does: Python venv + packages, frontend build (if Node is present), database check,
# then restarts the systemd service if it is installed.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE=finance-management-calendar
VENV="$APP_DIR/venv"
cd "$APP_DIR"

say() { printf '\n==> %s\n' "$*"; }

# Files copied from Windows may have CRLF line endings
sed -i 's/\r$//' deploy/*.sh deploy/*.service deploy/*.conf deploy/env.production.example 2>/dev/null || true

# ---- settings --------------------------------------------------------------
if [ ! -f backend/.env ]; then
    cp deploy/env.production.example backend/.env
    chmod 600 backend/.env
    say "Created backend/.env from the template."
    echo "    Edit it now (SECRET_KEY, DB_PASSWORD, ADMIN_PASSWORD, PORT, APP_BASE_URL), then run this script again."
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

# ---- Python ------------------------------------------------------------------
say "Python packages"
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install --quiet --upgrade pip wheel
"$VENV/bin/pip" install --quiet -r backend/requirements.txt

# ---- Frontend ----------------------------------------------------------------
# Built here if Node.js 20.19+ is installed; otherwise upload frontend/dist built on your PC.
if command -v npm >/dev/null 2>&1 && [ "${SKIP_FRONTEND_BUILD:-0}" != "1" ]; then
    say "Building frontend"
    (cd frontend && npm ci --no-audit --no-fund && npm run build)
else
    say "Skipping frontend build (no npm or SKIP_FRONTEND_BUILD=1) - using the uploaded frontend/dist"
fi
if [ ! -f frontend/dist/index.html ]; then
    echo "frontend/dist/index.html is missing: run 'npm run build' in frontend/ on your PC and upload frontend/dist." >&2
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
    PORT="$(grep -E '^PORT=' backend/.env | cut -d= -f2- || echo 5010)"
    if curl -fsS -o /dev/null "http://127.0.0.1:${PORT}/"; then
        say "OK - app answers on 127.0.0.1:${PORT}"
    else
        echo "App did not answer on 127.0.0.1:${PORT}. See: sudo journalctl -u $SERVICE -n 100" >&2
        exit 1
    fi
else
    say "Service not installed yet - see deploy/README.md, step 5."
fi
