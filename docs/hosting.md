# Hosting QueueLess

This is how to put QueueLess on the internet so students can use it, and how to get your work onto
GitHub first. It uses the files that are already in this repository (`deploy/`): two Docker images
(the backend and the frontend) and a proxy (Caddy) that gives the site HTTPS.

**What was tested and what was not.** The images' build files and the Compose files are the starter's
own and its tests pass. Docker was not installed on the machine that built QueueLess, so the steps below
were **not run end to end**. They follow `deploy/README.md` and `deploy/proxy/README.md` exactly.
The first time you run them, expect to read one error message and fix one thing.

## 1. Get the work onto GitHub

You do these steps; an agent in this repository never pushes or merges.

```
git push                         # the branch 2-queueless goes to GitHub
gh pr checks 3                   # wait until every line says pass
gh pr view 3 --web               # read the pull request once
gh pr merge 3 --squash --delete-branch   # puts it on main
git switch main && git pull
```

The repository is private. To make the project public (a showcase on your profile), set it in
GitHub: Settings, then "Change repository visibility". Before that, read `docs/guides/data-rules.md`
and check that no secret is in the history (`make check` already scans for secrets).

## 2. What you need to host it

| Need | Notes |
|---|---|
| A small server | Any Ubuntu 24.04 machine with 1 GB of memory and 10 GB of disk. Examples: Oracle Cloud "Always Free", Hetzner, DigitalOcean, a school server. |
| A web name | Your own domain, or a free one: if the server's address is `203.0.113.7`, then `203-0-113-7.sslip.io` points to it with no setup. |
| Open ports | 80 and 443 to the internet (for the certificate and the site). |
| Docker | Docker Engine with Compose v2.23 or newer. |

## 3. Put the app on the server

On the server:

```
# Docker (the official script)
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER   # then log out and in, so docker works without sudo

# the repository is private: log in first (`gh auth login`, then `gh repo clone mahadali-coder/queueless`),
# or use a deploy key / token; once it is public a plain git clone works
gh repo clone mahadali-coder/queueless
cd queueless

# The app's settings file. It holds no secret.
sudo mkdir -p /etc/queueless
sudo tee /etc/queueless/app.env >/dev/null <<'EOF'
APP_ENV=production
COOKIE_SECURE=true
LOG_LEVEL=INFO
OTEL_EXPORTER_OTLP_ENDPOINT=
EOF

# Build and start (the release is the commit; the data lives in the volume queueless-data)
export APP_NAME=queueless
export APP_TAG=$(git rev-parse --short=12 HEAD)
export APP_VOLUME=queueless-data
export APP_ENV_FILE=/etc/queueless/app.env
docker compose -p queueless -f deploy/compose.yaml up -d --build
```

Check that it runs: `curl http://127.0.0.1:3040/api/health` should print `{"status":"ok",...}`.
The database is made and migrated when the backend starts.

`APP_ENV=production` makes the app refuse to start with `COOKIE_SECURE=false`, so sign in only works
over HTTPS: that is the next step. Leave `OTEL_EXPORTER_OTLP_ENDPOINT` empty unless you also run
OpenObserve (`deploy/observe`).

## 4. Add HTTPS with the proxy

```
mkdir -p ~/.config/queueless
cp deploy/proxy/proxy.env.example ~/.config/queueless/proxy.env
chmod 600 ~/.config/queueless/proxy.env
# edit it: APP_NAME=queueless  SITE_ADDRESS=your.web.name  TLS_ISSUER=acme
docker compose --env-file ~/.config/queueless/proxy.env -p queueless-proxy \
  -f deploy/proxy/compose.yaml up -d
```

Open `https://your.web.name/`. It goes to `/queues`. Then, as the last check (point `QUEUE-80` of the spec):
sign up, save the recovery code, report a place, and look at the leaderboard.

**Do not run the demo command on the live server.** It writes simulated reports and eight simulated
nicknames (`docs/specs/queues.md`, `QUEUE-25`). It is for your laptop.

## 5. Keep it healthy

**Update** (after a merge to `main`):

```
cd queueless && git pull
export APP_NAME=queueless APP_TAG=$(git rev-parse --short=12 HEAD) APP_VOLUME=queueless-data \
  APP_ENV_FILE=/etc/queueless/app.env
docker compose -p queueless -f deploy/compose.yaml up -d --build
```

New migrations run when the backend starts. Data is never deleted by an update. Never use
`docker compose down -v`: it deletes the volume with the database.

**Back up the database** every day. SQLite's own backup is safe while the app runs. Save this as
`~/queueless-backup.sh` (it sets everything cron would not):

```
#!/bin/sh
set -e
umask 077                                   # only you can read the backups
cd ~/queueless
export APP_NAME=queueless APP_TAG=backup APP_VOLUME=queueless-data \
  APP_ENV_FILE=/etc/queueless/app.env
C="docker compose -p queueless -f deploy/compose.yaml"
mkdir -p ~/backups && chmod 700 ~/backups
$C exec -T backend python -c "import sqlite3; s=sqlite3.connect('/data/app.db'); d=sqlite3.connect('/data/backup.db'); s.backup(d); d.close()"
docker cp "$($C ps -q backend)":/data/backup.db ~/backups/queueless-$(date +%F).db
find ~/backups -name 'queueless-*.db' -mtime +30 -delete   # keep 30 days
```

Then `chmod +x ~/queueless-backup.sh`, run it once by hand to see it work, and add it to `crontab -e`:
`15 3 * * * /home/YOU/queueless-backup.sh`. Copy `~/backups` off the server now and then. A backup holds
everything: accounts, hashed passwords, sessions and recovery-code hashes, so keep it private, and
know that restoring an old backup brings back old sessions and passwords.

**Look at it** (in a new shell, set the four `APP_` variables as in step 3 first):
`docker compose -p queueless -f deploy/compose.yaml logs -f backend`. A log line holds
the route and the status; it never holds a nickname, a password or a query.

## 6. Other places to host it

The two images work on any host that runs containers and keeps a disk for the database file (the
database is a file, `DATABASE_PATH=/data/app.db`, so it needs a persistent volume). A free host
that wipes its disk on every restart will lose accounts and points, so avoid those. Platforms such as
Fly.io or Railway can run the two Dockerfiles (`deploy/backend.Dockerfile`, `deploy/frontend.Dockerfile`);
the frontend must reach the backend at the address given as its `API_URL` build argument. These were
not tried.

## 7. Things to know before real students use it

- **Accounts are a nickname and a password.** There is no email, so a lost password and a lost
  recovery code cannot be fixed by anyone; that is on purpose.
- **Anyone can lock a named account for 15 minutes** by typing wrong passwords or wrong recovery codes (the
  leaderboard shows nicknames). It is what the spec asks for (`QUEUE-37`); the sign in and the recovery share the limit.
- **The person who runs the server can match reports to points by place and time** (the app does not show it,
  and the About page says so). Run it for people who trust you, or do not keep backups longer than needed.
- **Accounts made before the recovery code existed have none**, and nothing issues one later. On a new server
  every account has one.
- **The places marked "unconfirmed"** in `docs/specs/queues.md` should be checked on campus before launch.
- **Be clear that it is a student project.** The footer and the About page already say reports can be wrong.
