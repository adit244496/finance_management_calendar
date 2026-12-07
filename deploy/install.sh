#!/usr/bin/env bash
# =============================================================================
#  Facility DSR - complete server setup for neofacility.ambujaneotia.com
#
#  Run as srvadmin (NOT with sudo) from the git checkout, after backend/.env is filled in:
#      cd ~/finance_management_calendar/finance_management_calendar
#      bash deploy/install.sh
#
#  It does, in order (each step skips what already exists, so it is safe to run again):
#    1. checks backend/.env
#    2. Python virtualenv (backend/venv) + packages
#    3. checks the port (PORT in .env) is free or already ours
#    4. PostgreSQL role + database from .env (only creates; never alters or drops anything)
#    5. creates the app tables / default data
#    6. systemd service "neofacility" (start at boot, restart on crash)
#    7. Nginx: its own snippet + its own site file only, tested with `nginx -t`, rolled back on error
#    8. HTTPS certificate with certbot
#    9. health checks
#
#  Other apps are not touched: no other nginx site, service, database or role is changed, and nginx is only
#  reloaded (never restarted) after `nginx -t` passes.
# =============================================================================
set -euo pipefail

DOMAIN="neofacility.ambujaneotia.com"
SERVICE="neofacility"
SITE_NAME="neofacility"
SNIPPET="/etc/nginx/snippets/neofacility-proxy.conf"
SITE_AVAILABLE="/etc/nginx/sites-available/$SITE_NAME"
SITE_ENABLED="/etc/nginx/sites-enabled/$SITE_NAME"
UNIT_FILE="/etc/systemd/system/$SERVICE.service"

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$APP_DIR/backend/venv"
ENV_FILE="$APP_DIR/backend/.env"
RUN_USER="$(id -un)"
RUN_GROUP="$(id -gn)"

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()   { printf '    \033[32mOK\033[0m %s\n' "$*"; }
warn() { printf '    \033[33mWARNING\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mSTOPPED:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "run this as srvadmin, not as root / with sudo (it calls sudo itself where needed)."
cd "$APP_DIR"
sudo -v || die "sudo is needed for the systemd, nginx and certbot steps."

# -----------------------------------------------------------------------------
step "1/9  Checking backend/.env"
[ -f "$ENV_FILE" ] || die "backend/.env not found. Copy deploy/env.production.example to backend/.env and fill it in."
sed -i 's/\r$//' "$ENV_FILE"          # in case it was edited on Windows
chmod 600 "$ENV_FILE"
if grep -q 'CHANGE-ME' "$ENV_FILE"; then die "backend/.env still contains CHANGE-ME values."; fi
ok "found, permissions set to 600"

# -----------------------------------------------------------------------------
step "2/9  Python virtualenv and packages"
if ! python3 -c 'import ensurepip' 2>/dev/null; then
    warn "python3-venv missing - installing it"
    sudo apt-get update -qq
    sudo apt-get install -y python3-venv
fi
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip wheel
"$VENV/bin/pip" install --quiet -r backend/requirements.txt
ok "$("$VENV/bin/python" --version) in backend/venv"

# Read the settings exactly as the app does (backend/.env + app/config.py)
eval "$(cd backend && "$VENV/bin/python" - <<'PY'
import os, shlex
from sqlalchemy.engine import make_url
from app.config import Config, DEFAULT_SECRET
u = make_url(Config.DATABASE_URL)
vals = {
    "APP_PORT": os.environ.get("PORT", ""),
    "APP_HOST": os.environ.get("HOST", ""),
    "APP_ENV_MODE": Config.APP_ENV,
    "DATA_DIR": Config.DATA_DIR,
    "BASE_URL": Config.APP_BASE_URL,
    "WEAK_SECRET": "1" if Config.SECRET_KEY == DEFAULT_SECRET or len(Config.SECRET_KEY) < 32 else "0",
    "DB_DRIVER": u.drivername,
    "DB_HOST": u.host or "",
    "DB_USER": u.username or "",
    "DB_PASS": u.password or "",
    "DB_NAME": u.database or "",
}
for k, v in vals.items():
    print(f"{k}={shlex.quote(str(v))}")
PY
)"

[ -n "$APP_PORT" ] || die "PORT is not set in backend/.env (use PORT=8020)."
[[ "$APP_PORT" =~ ^[0-9]+$ ]] || die "PORT in backend/.env is not a number: $APP_PORT"
[ "$APP_HOST" = "127.0.0.1" ] || warn "HOST is '${APP_HOST:-0.0.0.0 (default)}' - use HOST=127.0.0.1 so only nginx can reach the app."
[ "$APP_ENV_MODE" = "production" ] || warn "APP_ENV is '$APP_ENV_MODE' - use APP_ENV=production on the server."
[ "$WEAK_SECRET" = "0" ] || die "SECRET_KEY is missing or too short. Use: python3 -c \"import secrets; print(secrets.token_urlsafe(64))\""
[ "$BASE_URL" = "https://$DOMAIN" ] || warn "APP_BASE_URL is '$BASE_URL' - email links should use https://$DOMAIN"
ok "port $APP_PORT, env $APP_ENV_MODE, data folder $DATA_DIR"

# -----------------------------------------------------------------------------
step "3/9  Checking port $APP_PORT"
if [ -n "$(ss -ltnH "sport = :$APP_PORT" 2>/dev/null)" ]; then
    if systemctl is-active --quiet "$SERVICE"; then
        ok "in use by $SERVICE itself (re-run) - fine"
    else
        sudo ss -ltnp "sport = :$APP_PORT" >&2 || true
        die "port $APP_PORT is already used by another program (above). Pick a free PORT in backend/.env and run again."
    fi
else
    ok "free"
fi

# -----------------------------------------------------------------------------
step "4/9  PostgreSQL role and database"
if [[ "$DB_DRIVER" != postgresql* ]]; then
    warn "database is not PostgreSQL ($DB_DRIVER) - skipped"
elif [[ -n "$DB_HOST" && "$DB_HOST" != "localhost" && "$DB_HOST" != "127.0.0.1" ]]; then
    warn "database server is $DB_HOST (not this machine) - skipped; create the database there yourself"
else
    command -v psql >/dev/null || die "PostgreSQL is not installed on this server."
    [ -n "$DB_USER" ] && [ -n "$DB_NAME" ] || die "DB_USER and DB_NAME must be set in backend/.env."
    # Only CREATE what is missing. Existing roles (e.g. postgres, other apps' users) are never altered.
    (cd /tmp && sudo -u postgres psql -q -X -v ON_ERROR_STOP=1 \
        -v u="$DB_USER" -v pw="$DB_PASS" -v db="$DB_NAME" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'u', :'pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'u') \gexec
SELECT format('CREATE DATABASE %I OWNER %I ENCODING %L TEMPLATE template0', :'db', :'u', 'UTF8')
 WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
SQL
    )
    ok "role '$DB_USER' and database '$DB_NAME' are present"
fi

# -----------------------------------------------------------------------------
step "5/9  App tables and default data"
mkdir -p "$DATA_DIR"
if ! (cd backend && "$VENV/bin/python" manage.py db-check); then
    die "could not connect to / prepare the database. If the role '$DB_USER' already existed, its password
         may differ from DB_PASSWORD in backend/.env. Fix one of them and run again."
fi
ok "database ready"

# -----------------------------------------------------------------------------
step "6/9  systemd service '$SERVICE'"
TMP_UNIT="$(mktemp)"
sed -e "s#/home/srvadmin/finance_management_calendar/finance_management_calendar#$APP_DIR#g" \
    -e "s#^User=.*#User=$RUN_USER#" -e "s#^Group=.*#Group=$RUN_GROUP#" \
    deploy/neofacility.service > "$TMP_UNIT"
sudo install -m 644 "$TMP_UNIT" "$UNIT_FILE"
rm -f "$TMP_UNIT"
sudo systemctl daemon-reload
sudo systemctl enable --quiet "$SERVICE"
sudo systemctl restart "$SERVICE"

printf '    waiting for the app on 127.0.0.1:%s ' "$APP_PORT"
for _ in $(seq 1 30); do
    if curl -fsS -o /dev/null "http://127.0.0.1:$APP_PORT/"; then break; fi
    printf '.'; sleep 1
done
echo
if ! curl -fsS -o /dev/null "http://127.0.0.1:$APP_PORT/"; then
    sudo journalctl -u "$SERVICE" -n 40 --no-pager >&2 || true
    die "the app did not start (log above). Fix it, then run this script again."
fi
ok "running and enabled at boot"

# -----------------------------------------------------------------------------
step "7/9  Nginx site for $DOMAIN"
command -v nginx >/dev/null || die "nginx is not installed."

# Another site already answering for this domain?
CONFLICT="$(sudo grep -RlE "server_name[^;]*[[:space:]]${DOMAIN//./\\.}([[:space:]]|;)" \
             /etc/nginx/sites-enabled /etc/nginx/conf.d 2>/dev/null | grep -vx "$SITE_ENABLED" || true)"
[ -z "$CONFLICT" ] || die "another nginx file already uses server_name $DOMAIN: $CONFLICT - not touching it."

BACKUP_DIR="$(mktemp -d)"
for f in "$SNIPPET" "$SITE_AVAILABLE"; do
    if sudo test -f "$f"; then sudo cp -p "$f" "$BACKUP_DIR/$(basename "$f")"; fi
done
HAD_LINK=0; [ -L "$SITE_ENABLED" ] && HAD_LINK=1

rollback() {
    warn "nginx -t failed - restoring the previous neofacility files (other sites untouched)"
    for f in "$SNIPPET" "$SITE_AVAILABLE"; do
        if [ -f "$BACKUP_DIR/$(basename "$f")" ]; then sudo cp -p "$BACKUP_DIR/$(basename "$f")" "$f"; else sudo rm -f "$f"; fi
    done
    [ "$HAD_LINK" = 1 ] || sudo rm -f "$SITE_ENABLED"
}

sudo install -m 644 deploy/neofacility-proxy.conf "$SNIPPET"
if sudo grep -q "managed by Certbot" "$SITE_AVAILABLE" 2>/dev/null; then
    # Already has HTTPS from an earlier run: keep certbot's edits, only make sure the port matches .env.
    sudo sed -i -E "s#127\.0\.0\.1:[0-9]+#127.0.0.1:$APP_PORT#g" "$SITE_AVAILABLE"
    ok "existing HTTPS site kept (port set to $APP_PORT)"
else
    sed "s#127\.0\.0\.1:8020#127.0.0.1:$APP_PORT#g" deploy/nginx-neofacility.conf > "$BACKUP_DIR/site.new"
    sudo install -m 644 "$BACKUP_DIR/site.new" "$SITE_AVAILABLE"
fi
sudo ln -sfn "$SITE_AVAILABLE" "$SITE_ENABLED"

if ! sudo nginx -t 2>"$BACKUP_DIR/nginx-test.log"; then
    cat "$BACKUP_DIR/nginx-test.log" >&2
    rollback
    sudo nginx -t >/dev/null 2>&1 || warn "nginx -t still fails after rollback: the error is in another site's file, not ours."
    die "nginx configuration test failed (above). Nothing was reloaded; other sites keep running."
fi
sudo systemctl reload nginx
rm -rf "$BACKUP_DIR"
ok "site enabled, nginx reloaded"

# -----------------------------------------------------------------------------
step "8/9  HTTPS certificate"
if sudo grep -q "managed by Certbot" "$SITE_AVAILABLE"; then
    ok "already configured"
elif ! getent hosts "$DOMAIN" >/dev/null; then
    warn "$DOMAIN does not resolve yet. Add the DNS A record, then run:"
    echo "      sudo certbot --nginx -d $DOMAIN --redirect"
else
    if ! command -v certbot >/dev/null; then
        sudo apt-get install -y certbot python3-certbot-nginx
    fi
    if sudo certbot --nginx -d "$DOMAIN" --redirect --non-interactive --agree-tos; then
        ok "certificate installed, HTTP redirects to HTTPS"
    else
        warn "certbot did not finish (see above). Run it by hand: sudo certbot --nginx -d $DOMAIN --redirect"
    fi
fi

# -----------------------------------------------------------------------------
step "9/9  Health checks"
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$APP_PORT/" || true)"
echo "    app        http://127.0.0.1:$APP_PORT/        -> $code"
code="$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $DOMAIN" "http://127.0.0.1/" || true)"
echo "    nginx      http://$DOMAIN (local)  -> $code   (301 = redirect to HTTPS, fine)"
if sudo grep -q "managed by Certbot" "$SITE_AVAILABLE"; then
    code="$(curl -sk -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/" || true)"
    echo "    https      https://$DOMAIN/ (local)  -> $code"
fi

cat <<EOF

Done. Open https://$DOMAIN and sign in as the ADMIN_USERNAME from backend/.env
(the first sign-in asks for a new password). Then set the mail server under
Administration -> Email reports -> Mail server.

  Service logs : journalctl -u $SERVICE -f
  App log      : $DATA_DIR/logs/app.log
  Nginx log    : /var/log/nginx/neofacility.error.log
  Update later : git pull && bash deploy/deploy.sh
EOF
