# Deploying on the Azure VM (Ubuntu)

Server: `4.224.153.24`, user `srvadmin`, code at `/home/srvadmin/finance_management_calendar/finance_management_calendar`,
virtualenv at `backend/venv`. If any of these differ, edit `neofacility.service` before installing it.

Azure only lets ports 80, 443 and 8080 in, and other sites already use them, so this app shares 80/443 by
hostname (`neofacility.ambujaneotia.com`, DNS A record -> 4.224.153.24) with Let's Encrypt HTTPS:

| What | Address |
|---|---|
| Web app and API (one Flask/Waitress process) | `https://neofacility.ambujaneotia.com` -> Waitress on `127.0.0.1:8020` |

Ports used by apps on this VM behind Nginx:

| Port | App |
|---|---|
| 8019 | broker-api (`neocp.ambujaneotia.com`) |
| **8020** | **Facility DSR (`neofacility.ambujaneotia.com`)** |

This VM hosts other apps on ports 80, 8080, 8081 and more. Never remove or edit their files in
`/etc/nginx/sites-enabled/`.

## Quick way: one script
Once the code is cloned (step 3) and `backend/.env` is filled in:
```bash
cd ~/finance_management_calendar/finance_management_calendar
bash deploy/install.sh
```
It runs steps 1-6 below by itself: virtualenv and packages, port check, PostgreSQL role and database,
tables, systemd service, nginx site (tested, rolled back on error) and the HTTPS certificate. It is safe to
run again and only creates or changes the `neofacility` files, service and database. The steps below are
the same work done by hand.

## 0. DNS and ports
- Add a DNS **A record**: `neofacility.ambujaneotia.com` -> `4.224.153.24`. Check it with `nslookup neofacility.ambujaneotia.com`.
- Azure NSG: **80** and **443** are already open. Do **not** open 8020 or 5432.
- Make sure 8020 is free on the VM; no output means it's free:
  ```bash
  sudo ss -ltnp | grep ':8020 '
  ```
  If something already uses it, pick another port and change it in `backend/.env` (`PORT`) and in
  `deploy/nginx-neofacility.conf` (every `127.0.0.1:8020`).

## 1. Packages
Already installed for the broker app; this only adds anything missing:
```bash
sudo apt update
sudo apt install -y nginx postgresql python3-venv python3-dev libpq-dev curl
```

## 2. Database
```bash
sudo -u postgres psql
```
```sql
CREATE USER facility_dsr WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE facility_dsr OWNER facility_dsr ENCODING 'UTF8' TEMPLATE template0;
\q
```
The app creates its tables, default roles and masters, and the first admin on its first start.

## 3. Code and settings
```bash
cd ~/finance_management_calendar
git clone https://github.com/adit244496/finance_management_calendar.git
cd finance_management_calendar
bash deploy/deploy.sh          # first run: creates backend/.env from deploy/env.production.example and stops
nano backend/.env
```
Values to set in `backend/.env`. Port, domain, data folder and proxy settings are already filled in.
```ini
SECRET_KEY=        # python3 -c "import secrets; print(secrets.token_urlsafe(64))"
DB_PASSWORD=       # the password from step 2
ADMIN_PASSWORD=    # first sign-in as "admin"; it must be changed then
```
`APP_ENV=production` refuses to start without a real `SECRET_KEY`. `journalctl -u neofacility` shows why.

```bash
bash deploy/deploy.sh          # venv + packages, database check (creates the tables)
```
Uploads, photos, logs and backups go in `~/finance_management_calendar/data`, outside the git checkout.

## 4. Frontend
`frontend/dist` (the built web app) is committed to git and served by the backend: nothing to do on the
server, and no Node.js needed. After a frontend change, run `npm run build` in `frontend/` on your laptop,
then commit and push.

## 5. Run it as a service
```bash
sudo cp deploy/neofacility.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now neofacility
systemctl status neofacility             # should say active (running)
curl -I http://127.0.0.1:8020/           # HTTP/1.1 200 OK
```

## 6. Nginx
```bash
cd ~/finance_management_calendar/finance_management_calendar
sudo cp deploy/neofacility-proxy.conf /etc/nginx/snippets/neofacility-proxy.conf
sudo cp deploy/nginx-neofacility.conf /etc/nginx/sites-available/neofacility
sudo ln -sf /etc/nginx/sites-available/neofacility /etc/nginx/sites-enabled/neofacility
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d neofacility.ambujaneotia.com
```
Check from your laptop: `https://neofacility.ambujaneotia.com` should show the sign-in page. Sign in as `admin`, then
set the mail server under **Administration -> Email reports -> Mail server**.

## Updating after a code change
```bash
cd ~/finance_management_calendar/finance_management_calendar && git pull
bash deploy/deploy.sh      # packages, schema update (additive only), restart, health check
```
If `deploy/nginx-neofacility.conf` or `neofacility-proxy.conf` changed, repeat the copy lines of step 6 and run
`sudo nginx -t && sudo systemctl reload nginx`.

## Logs
```bash
journalctl -u neofacility -f                                   # service output
tail -f ~/finance_management_calendar/data/logs/app.log        # app log
tail -f /var/log/nginx/neofacility.error.log                   # nginx
```

## Backups
Nightly database dump and data folder (`crontab -e`):
```
15 2 * * * pg_dump -U facility_dsr -h localhost -F c -f /home/srvadmin/backups/facility_dsr_$(date +\%F).dump facility_dsr
30 2 * * * tar -czf /home/srvadmin/backups/facility_data_$(date +\%F).tgz -C /home/srvadmin/finance_management_calendar data
```
Run `mkdir -p ~/backups` first (it may already exist for the broker app). Add a `~/.pgpass` line
(`localhost:5432:facility_dsr:facility_dsr:<password>`, mode 600).

## Troubleshooting
| Symptom | Check |
|---|---|
| `502 Bad Gateway` | `systemctl status neofacility`; the port in nginx must match `PORT` in `backend/.env` |
| Service keeps restarting | `journalctl -u neofacility -n 100`: usually the DB password or `SECRET_KEY` |
| `Address already in use` | another app took 8020: choose a new port (step 0) |
| `413 Request Entity Too Large` | `client_max_body_size` in the site file |
| Users see an old version after an update | Ctrl+F5 once; `/sw.js` is never cached, so it clears on the next visit |
