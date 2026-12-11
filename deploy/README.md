# Production kit

The parts a project needs to run on its own host: images tagged with the commit, a test copy
checked before production, and a proxy in front.

**The deployer is not included yet.** `deploy.py` is a placeholder, so nothing here deploys
the app. You build the images and run the Compose files by hand. Deploying is on the roadmap
(row 4 of [the status page](../docs/STATUS.md)). A project that does not want the kit removes
`deploy` from `PRODUCT_PARTS` in `.factory/config.env`.

- [The TLS proxy](proxy/README.md): Caddy in its own Compose project, started once by the owner.
- [The watch](watch/README.md): a scheduled workflow that turns health, deploy, backup, disk and
  log-tool alerts into issues; off until the owner sets `WATCH_ENABLED=yes`.

## What it is

| File | What it does |
|---|---|
| `backend.Dockerfile`, `frontend.Dockerfile` | The two images. Both run as the user `app` (uid 10001). The backend listens on `8020` inside its container, writes no access log, keeps its database in `/data` and has a health check on `/health/live`. Base images are pinned by digest and listed in `factory/tools.yaml` |
| `compose.yaml` | The app: services `backend` and `frontend`. One file for both copies, always run with `-p` |
| `service.yaml` | The deploy target, the owners and the targets (the tables below) |
| `proxy/` | The TLS proxy |
| `observe/` | OpenObserve, optional: logs, traces and alerts ([its README](observe/README.md)) |
| `watch/` | The watch: a scheduled check of production that opens issues ([its README](watch/README.md)) |
| `deploy.py` | A placeholder for the deployer, which is not written yet. It marks the part `deploy` for the gate |
| `tests/` | The kit's tests (`make test` runs them) |

**Three Compose projects per app.** `<service>` is production and `<service>-test` the test
copy; both come from `compose.yaml` and are the only two projects the deployer starts. The proxy
(`<service>-proxy`) is its own project, joined to production's network and started once by the
owner. OpenObserve (`<service>-observe`) is a fourth, optional and also the owner's
([`deploy/observe`](observe/README.md)). So a project's
name never ends in `-test`, `-proxy` or `-observe`; `make new-project` refuses such a name.

**The settings of `compose.yaml`.** The deployer sets each of them; started by hand, you set
them yourself. Each one without a default stops Compose with its name when it is missing:

| Setting | What it is | Default |
|---|---|---|
| `APP_NAME` | The service name: the images are `<APP_NAME>/backend` and `<APP_NAME>/frontend` | none |
| `APP_TAG` | The release: the commit's first 12 characters | none |
| `APP_VOLUME` | The copy's data volume (`<service>-data` or `<service>-test-data`) | none, so a forgotten setting never mounts production's data |
| `APP_ENV_FILE` | The app's settings file on the host | none |
| `APP_PORT` | The one published port, the frontend's | `3040` |
| `APP_BIND` | The address that port is bound to | `127.0.0.1` |

The backend is never published: only the frontend is, and it reaches the backend inside the
project's network. Both services keep their logs as `json-file`, at most 3 files of 10 MB.

To see what Compose would run, without starting anything:

```
APP_NAME=<service> APP_TAG=000000000000 APP_VOLUME=<service>-test-data APP_ENV_FILE=/dev/null \
  APP_PORT=3041 docker compose -p <service>-test -f deploy/compose.yaml config
```

## Target, owners and targets

`deploy/service.yaml` holds these values; a test checks that the tables below match it. Both
copies run on the same host, from the same images and the same settings file. `make new-project`
writes the project's name as `service`; below it is the starter's `app`.

| Copy | Compose project | Port | Reached from | Data |
|---|---|---|---|---|
| Test copy | `app-test` | `3041` on `127.0.0.1` (host only) | the deployer, the restore test | volume `app-test-data`; empty, or a restored backup |
| Production | `app` | `3040` on `127.0.0.1` (host only) | users, through the proxy | volume `app-data` |

Production is bound to the host's loopback address by default, so only the proxy faces the
network. Its release check calls no model.

| Item | Key | Value |
|---|---|---|
| Service owner | `owner` | `@mahadali-coder` |
| Alert owner (the repository variable `ALERT_OWNER`) | `alert_owner` | `@mahadali-coder` |
| May run `--undo` | `undo_by` | the alert owner |
| The deployer is installed | `deployer` | `off`: the deployer is not written yet. While it is off, the watch does not run its deploy and backup checks |
| OpenObserve | `observe` | `on` |
| The off-host backup copy | `offsite` | `off` until the owner sets an off-host command |
| Production up | `production_up_percent` | ≥ `99` % of the watch's health samples in a week |
| Merge → live | `merge_to_live_minutes` | median ≤ `10` min, none over `15` min |
| Backup | `backup_max_age_hours` | newest ≤ `26` h old |
| Off-host copy | `offsite_max_age_hours` | newest ≤ `26` h old, while the off-host copy is on |
| Restore test | `restore_test_max_days` | at least every `31` days |
| Way back | `undo_max_seconds` | `--undo` done in ≤ `120` s |
| OpenObserve heartbeat | `observe_heartbeat_max_minutes` | ≤ `45` min old |
| Request time | `request_p95_seconds` | 95 % of requests in ≤ `20` s |
| OpenObserve retention | `observe_retention_days` | `30` days |
| OpenObserve data | `observe_data_max_gb` | ≤ `5` GB |
| Free disk | `disk_free_min_gb` | ≥ `5` GB |

**What happens when a target is missed:** the weekly review reads the Reliability group of the
weekly summary; a target missed two weeks running is the review's pick.
