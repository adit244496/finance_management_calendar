# Deploying Facility DSR on the existing Linux server

Runs next to the other apps without touching them:

- **Waitress** (the app's own server) listens on `127.0.0.1:5010`, so it can't be reached directly from outside.
- **nginx** adds one new site for a sub-domain and passes requests to that port.
- **systemd** runs the app as `finance-management-calendar`: it starts at boot and restarts after a crash.
- **PostgreSQL** gets its own user and database.
- Uploads, logs and backups go in `~/finance_management_calendar/data`, outside the code folders.

Layout on the server:

```
/home/srvadmin/finance_management_calendar/
├── backend/          (code; backend/.env holds the settings)
├── frontend/dist/    (built web app, served by the backend)
├── deploy/           (these files)
├── venv/             (Python packages, created by deploy.sh)
└── data/             (uploads, logs, backups: back this up)
```

> The app must be at the **root of its own host name** (for example `dsr.yourcompany.com`). It uses `/api`,
> `/sw.js` and `/manifest.webmanifest`, so it can't sit under a path such as `https://server/dsr/`.
> With no sub-domain available, see "No sub-domain" at the end.

---

## 1. Check the server (once)

```bash
# Is the port free? No output means it's free. Otherwise pick another and use it everywhere below.
sudo ss -ltnp | grep ':5010 '

python3 --version          # 3.10 or newer
sudo apt install -y python3-venv python3-dev libpq-dev curl   # if missing
nginx -v
psql --version             # PostgreSQL already there? Otherwise: sudo apt install -y postgresql
```

Node.js is **optional** on the server. `pack.ps1` builds the frontend on your PC. If the server has Node 20.19+,
`deploy.sh` rebuilds it there instead.

## 2. Create the database (once)

```bash
sudo -u postgres psql
```
```sql
CREATE USER facility_dsr WITH PASSWORD 'a-strong-password';
CREATE DATABASE facility_dsr OWNER facility_dsr ENCODING 'UTF8' TEMPLATE template0;
\q
```

The app creates its own tables on first start.

## 3. Upload the code

On your **Windows PC**, in the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File deploy\pack.ps1
scp finance_management_calendar.tar.gz srvadmin@SERVER:~/
```

On the **server**:

```bash
tar -xzf ~/finance_management_calendar.tar.gz -C ~/finance_management_calendar
cd ~/finance_management_calendar
sed -i 's/\r$//' deploy/deploy.sh      # only needed if the file picked up Windows line endings
```

(WinSCP works too: upload `backend`, `frontend` without `node_modules`, `deploy` and `requirements.txt`.
Never upload your PC's `backend/.env` or `backend/instance`.)

## 4. Settings and first install

```bash
cd ~/finance_management_calendar
bash deploy/deploy.sh          # the first run creates backend/.env from the template and stops
nano backend/.env
```

Fill in:

| Setting | Value |
|---|---|
| `SECRET_KEY` | output of `python3 -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `DB_PASSWORD` | the password from step 2 |
| `ADMIN_PASSWORD` | first admin password (must be changed at first sign-in) |
| `PORT` | `5010`, or the free port you picked |
| `APP_BASE_URL`, `CORS_ORIGINS` | `https://dsr.yourcompany.com` |

```bash
bash deploy/deploy.sh          # installs packages, checks the database, creates the tables
```

## 5. Run it as a service (once)

If your user, folder or port differ, edit the paths in `deploy/finance-management-calendar.service` first.

```bash
sudo cp deploy/finance-management-calendar.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now finance-management-calendar
sudo systemctl status finance-management-calendar
curl -I http://127.0.0.1:5010/          # should answer 200
```

## 6. nginx + HTTPS (once)

1. Point a DNS record for `dsr.yourcompany.com` at this server.
2. Edit `deploy/nginx-finance-management-calendar.conf`: replace `dsr.example.com` with your host name, and `5010` with your port if you changed it.
3. Install the site:

```bash
sudo cp deploy/nginx-finance-management-calendar.conf /etc/nginx/sites-available/finance-management-calendar
sudo ln -s /etc/nginx/sites-available/finance-management-calendar /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx      # nginx -t checks every site, so the other apps are safe
sudo certbot --nginx -d dsr.yourcompany.com        # HTTPS certificate + redirect
```

HTTPS is needed for the installable phone and desktop app (PWA) and secure sign-in.

Open `https://dsr.yourcompany.com` and sign in as `admin`. Then set the mail server under
**Administration → Email reports → Mail server**.

---

## Updating later

```powershell
# PC
powershell -ExecutionPolicy Bypass -File deploy\pack.ps1
scp finance_management_calendar.tar.gz srvadmin@SERVER:~/
```
```bash
# server
tar -xzf ~/finance_management_calendar.tar.gz -C ~/finance_management_calendar
bash ~/finance_management_calendar/deploy/deploy.sh    # packages, schema update, restart, health check
```

`backend/.env`, `data/` and `venv/` are kept. Database changes are additive only.

## Day-to-day

```bash
sudo systemctl restart finance-management-calendar
sudo journalctl -u finance-management-calendar -f            # live service output
tail -f ~/finance_management_calendar/data/logs/app.log      # app log
```

## Backups

Back up the database and the `data/` folder (photos, documents). For example, a nightly crontab entry
(`crontab -e`):

```cron
30 1 * * * pg_dump -h localhost -U facility_dsr -F c -f /home/srvadmin/backups/facility_dsr_$(date +\%F).dump facility_dsr && tar -czf /home/srvadmin/backups/facility_data_$(date +\%F).tgz -C /home/srvadmin/finance_management_calendar data
```

Create `/home/srvadmin/backups` first. To run `pg_dump` without a password prompt, put the password in
`~/.pgpass` (`localhost:5432:facility_dsr:facility_dsr:PASSWORD`, then `chmod 600 ~/.pgpass`).

## No sub-domain

If no DNS name can be added, give the app its own port in nginx. Change `listen 80;` to `listen 8085;`
(any free port), set `server_name _;`, open that port in the firewall (`sudo ufw allow 8085/tcp`) and use
`http://SERVER-IP:8085` in `APP_BASE_URL` and `CORS_ORIGINS`. It works, but without HTTPS the app can't be
installed as a PWA.

## Troubleshooting

| Symptom | Check |
|---|---|
| Service won't start | `sudo journalctl -u finance-management-calendar -n 100`, usually a DB password or `SECRET_KEY` problem |
| `502 Bad Gateway` | the service is down, or the port in nginx doesn't match `PORT` in `.env` |
| `413 Request Entity Too Large` | another nginx config overrides `client_max_body_size` |
| Address already in use | another app uses the port: pick a new `PORT`, update the nginx `upstream` |
| Users see an old version after an update | hard refresh (Ctrl+F5); `/sw.js` is served uncached, so it clears up on the next visit |
