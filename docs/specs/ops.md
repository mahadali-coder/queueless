# Ops: alerts and feedback

Two routes for production. The log tool's alerts call `POST /ops/alerts`; the watch reads `GET /ops/feedback`. Each route has its own bearer token. Code: `backend/src/app/api/ops.py` and `backend/src/app/services/ops.py`.

## Acceptance points

- [ ] OPS-1: `POST /ops/alerts` refuses a body over 1024 bytes with 413 before it reads the token, also when the request does not tell its length. Nothing is counted.
- [ ] OPS-2: Without `Bearer <OBSERVE_ALERT_TOKEN>` the alert route answers 401 and counts nothing: no token, a wrong token, an empty token and another scheme are all refused.
- [ ] OPS-3: While `OBSERVE_ALERT_TOKEN` is empty, every call of the alert route is refused with 401.
- [ ] OPS-4: A token is compared in constant time.
- [ ] OPS-5: A body that is exactly `{"alert": <name>}`, with a name of the log tool's alerts, answers 204 and counts the alert with the backend's own time: the count, the first and the last time.
- [ ] OPS-6: Any other body (a name not on the list, a field more, such as a time, or no JSON) answers 400 and is counted as `unknown-alert`.
- [ ] OPS-7: The list of names is the alerts of `deploy/observe/alerts.yaml` (`heartbeat`, `no-data`, `slow-request`, `model-errors`) and `unknown-alert`.
- [ ] OPS-8: A request with the header `X-Forwarded-Host` (one the frontend proxy forwarded) answers 404 before any other check, and nothing is counted.
- [ ] OPS-9: The frontend proxy answers `/api/ops/alerts` itself, also in other letter cases and with `.`, `..` or extra `/` in the path, and forwards the other paths under `/api/`. Every request it forwards, an encoded spelling of the alert route too, carries `X-Forwarded-Host`, so the backend refuses it (OPS-8).
- [ ] OPS-10: No token is written to the log.
- [ ] OPS-11: An alert is never an error: calls of the alert route add nothing to the error list.
- [ ] OPS-12: `GET /ops/feedback` answers 401 without `Bearer <FEEDBACK_READ_TOKEN>`. The alert token does not open it, and the feedback token does not open the alert route: each route reads only its own setting.
- [ ] OPS-13: While `FEEDBACK_READ_TOKEN` is empty, every call of the feedback route is refused with 401.
- [ ] OPS-14: The feedback has the fields `release`, `last_backup_at`, `last_offsite_at`, `alerts`, `observe_heartbeat_at`, `disk_free_bytes` and `errors`. The release is `RELEASE`, or `dev` when it is not set.
- [ ] OPS-15: The two backup times come from `backups.json` beside the database file. A missing file, a file that is not JSON, a folder, or a value that is not text gives null.
- [ ] OPS-16: `disk_free_bytes` is the free space on the disk of the database file, or null when it cannot be read.
- [ ] OPS-17: `observe_heartbeat_at` is the last time of the `heartbeat` alert, null before the first one.
- [ ] OPS-18: `errors` lists the unhandled errors by key, each with its count, first and last time, and release.
- [ ] OPS-19 (manual): `errors` holds at most 200 keys.
