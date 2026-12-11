# Health

The backend says whether it is up (live) and whether it can serve (ready). The deploy and the watch ask these routes. Code: `backend/src/app/api/health.py`.

## Acceptance points

- [ ] HEALTH-1: `GET /health` and `GET /health/live` answer 200 with the same body, `{"status": "ok", "release": <release>}`.
- [ ] HEALTH-2: The release is the `RELEASE` setting, or `dev` when it is not set.
- [ ] HEALTH-3: `GET /health/ready` answers 200 with the checks `database` and `migrations` both `ok` when the database file is there and every migration is applied.
- [ ] HEALTH-4: When the database file is missing, ready answers 503 with both checks `failed`, and the check does not make the file.
- [ ] HEALTH-5: When a migration is not applied, ready answers 503 with `database` `ok` and `migrations` `failed`.
- [ ] HEALTH-6: When the database or the migration check hangs, ready answers 503 with both checks `failed` within 4 seconds.
- [ ] HEALTH-7: Ready makes no call outside the process.
