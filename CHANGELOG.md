# Changelog

One file per change in `changelog.d/` (older lines under `Unreleased` still count). `make changelog-release VERSION=x.y.z` moves them under a new version heading.

## Unreleased

- The project queueless was started from the factory starter.

## 1.0.15 - 2026-12-08

- The frontend takes cross-spawn 7.1.1 for GHSA-w3gc-668g-rf8f (high, Windows only; a dev-only part of the ESLint packages), which made the package audit fail on every new project from 4 Dec; 7.1.1 is past the seven-day rule, so the one-off `minimumReleaseAgeExclude` for 7.1.0 in `frontend/pnpm-workspace.yaml` is gone. Existing projects: set `"cross-spawn@7": "7.1.1"` under `pnpm.overrides` in `frontend/package.json`, delete the `minimumReleaseAgeExclude` lines for `cross-spawn@7.1.0` in `frontend/pnpm-workspace.yaml`, and run `pnpm install` in `frontend` (issue #449).
- The frontend lock takes minimatch 11.0.10 for GHSA-3924-r96c-gp9w (low; a dev-only part of the ESLint packages), published 4 Dec; 11.0.10 is past the seven-day rule. Existing projects: add `"minimatch@11": "11.0.10"` under `pnpm.overrides` in `frontend/package.json`, run `pnpm install` in `frontend`, take the line out again and run `pnpm install` once more (issue #449).

## 1.0.13 - 2026-12-02

- The frontend image is built and runs on Node.js 26.13.1 (`node:26-slim`, pinned by digest) and installs pnpm 10.28.2 with npm, since Node.js 26 ships no corepack; the frontend's tests, lint, type check, build and browser test pass on 26, and Node.js 22 (22.22.2 or later) and 24 (24.15 or later) stay supported (`engines.node` unchanged). A project moves its own image with the starter's `deploy/frontend.Dockerfile` (issue #412).
- The frontend takes cross-spawn 7.1.0 for GHSA-ghv9-86vm-4v8m (critical, Windows only; a dev-only part of the ESLint packages), allowed by the owner before its seven days. Closes #438.

## 1.0.11 - 2026-11-17

- The backend's development packages include pytest-testmon 2.3.0, so `make check-changed` runs only the backend and deploy tests a change can affect; the gate's own test run is unchanged (issue #401).
- The README's "Start here" clones the latest release, found when the lines run (`TAG=$(gh release view ...)`, then `gh repo clone ... -- --branch "$TAG"`), so the commands hold no version number (issue #403).

## 1.0.10 - 2026-11-17

- README and the guides give the macOS start (a Mac with an Apple chip and Homebrew: `brew install git gh`), and `docs/STATUS.md` says what was checked on macOS and what was not (issue #384).
- next 16.4.2 → 16.4.6 in `frontend/`: advisory GHSA-mfr8-8qww-v76h (information disclosure with `use cache` through `unstable_cache()`; fixed in 16.4.5) made `dep_audit` and the frontend build fail (issue #397).

## 1.0.9 - 2026-11-16

- `CHANGELOG.md` has a section for each release from 1.0.2 to 1.0.8, and the release guide runs `make changelog-release` for the product and for the factory (issue #371).
- Agents have a factory skill, `.claude/skills/factory/SKILL.md`, that maps every setting and make target of the factory to its guide, so an agent can explain a setting and hand the person the exact lines to change (issue #371).
- The start commands of the README can be pasted as they are: the clone line names the real address, the project name is typed once (`NAME=my-project`), and the two machine commands are a block of their own (issue #374).

## 1.0.8 - 2026-11-16

- Living specs, part 5 (issue #347): the docs, the pull request template and the issue template describe the routine: the spec changes first, in the same pull request as the code, or the description says `No spec change: <reason>`; the weekly drift check files issues for specs and docs that no longer match the code (`docs/guides/checkers.md`).
- Living specs, part 4 (issue #347): the skeleton and the example now ship their specs in `docs/specs/` (92 points); each point names its test with `spec: <ID>` or is marked `(manual)`.
- factory-setup asks whether to turn on the spec review in CI and stores the checker model's settings, and its screen sets each stage apart, with one progress line during the first push (issue #360).
- `make next` no longer stops on a worktree left half removed by an earlier step: one with no work in it is removed, anything else is named with the commands to remove it (issue #362).
- A new project's spec review no longer fails as "too large" on every pull request: `factory-setup` points `DOCS_PATHS` at the project's own docs, the review cuts the docs to those a change touches when they are too large, and `make doctor` notes docs that are too large. A project made with 1.0.7: set `DOCS_PATHS=README.md docs/architecture.md docs/developer-guide.md docs/user-guide.md` in `.factory/config.env` (issue #363).
- The set-up summary says that the first `make next N=<n>` posts the spec on the issue, and that the build starts once an approver adds `spec-approved` (issue #364).
- The full local profile is now really local: T3 and T4 run on your own `coding` model and no job falls back to a hosted model (`ROUTE_FALLBACK_MODEL=none`) (issue #365).
- Design for a set-up stage "Models" and for the spec review and drift check on the person's machine, with any model it reaches (issue #365).
- `./factory-setup` asks how AI models work in the project (frontier only, hybrid or full local), `make models` shows and switches the model profile, and the spec review can run on your own machine with `make spec-review PR=<n>` and `make drift`; in a project with `ROUTE_` lines `make next` now starts Claude Code on the T4 model (opus) instead of your own default (issue #365).
- The README is short and current for 1.0.8 (one way to start, the AI models choice, the daily loop, links to the guides), and the set-up summary ends with the next commands for the chosen mode, `make gateway` included for Hybrid and Full local (issue #370).
- Backend: opentelemetry 1.45.2 clears advisory GHSA-mf5v-w3w3-f6cg (quadratic-time traceparent parsing) (#372).

## 1.0.7 - 2026-11-08

- The agent can work with its own GitHub login (a machine user): `./factory-setup --add agent-identity` asks the login and its fine-grained token and checks them, and the new guide `docs/guides/agent-identity.md` says how (issue #340).
- Backend: the telemetry shutdown test waits until the export has reached its endpoint instead of sleeping a fixed time, so a loaded machine no longer fails it (issue #343).
- The factory layer's changes of this release (the guard blocks the agent's reads of secrets, and more) are in `factory/CHANGELOG.md`, 1.0.7.

## 1.0.6 - 2026-11-07

- `make test-factory` and `make check` pass in a project that is set up: a set-up test no longer runs `./factory-setup --new` on the real clone (issue #338).
- `make new-project`'s `Next:` list starts with `make setup`, and the guides say to run `./install.sh` before `make new-project`, how long its gate takes, and how to take a new starter by `git merge` of a release tag (issue #338).
- The factory layer's changes of this release are in `factory/CHANGELOG.md`, 1.0.6.

## 1.0.5 - 2026-11-06

- A project keeps no step IDs and no changelog file per change: `./factory-setup --new` and `make new-project` set `STEP_RECORD=off` and `CHANGELOG_RECORD=off`, and the first commit has no step (issue #333).
- The docs say how work flows, in the new guide `docs/guides/how-work-flows.md`: talk to the agent, approve in chat, then `make next N=<n>` (issue #335).
- The factory layer's changes of this release (the check runs less often, one approval label for `make next`, approval in chat) are in `factory/CHANGELOG.md`, 1.0.5.

## 1.0.4 - 2026-11-05

- `./factory-setup` has its guide, `docs/guides/setup.md`, and the README and the docs index point to it (issue #309).
- `./factory-setup --new` starts the project on a fresh history by default (`--keep-history` keeps the starter's), keeps the example module as a reference by default (`make remove-example` deletes it later), runs the checks once at the first push, and stops without changes on a project that is already set up.
- `./factory-setup` asks whether to run CI on a runner of your own; `--add runner` asks only that (issue #319).
- The factory layer's changes of this release are in `factory/CHANGELOG.md`, 1.0.4.

## 1.0.3 - 2026-11-05

- `./factory-setup`, one script that turns a clone of the starter into a project on GitHub: the machine checks, the project's name, reset, owners, README, docs, licence and production kit, a private repository with its set-up issue, labels and board, the first commit and push, the first CI run, and a one-screen summary. In this release run it once, on a fresh clone (fixed in 1.0.4).
- `make new-project` keeps the starter's history; its closing lines give the commit, the `starter` remote and the first push.
- The tests that pin the starter's own README, LICENSE or owner placeholders are skipped in a project, so a project's own README no longer turns the gate red.

## 1.0.2 - 2026-11-02

- The package audit accepts GHSA-g3hv-75wg-m249 (minimatch, dev-only, in the frontend's lint packages) until 2027-01-10: its only fix is a major version the lint packages do not use (issue #277).
- The fresh project test takes a free port from the system, so two gates on one machine (two worktrees) no longer clash on port 8120 (issue #283).
- The factory layer's changes of this release (the guard, the project's own secret-scan allowlist) are in `factory/CHANGELOG.md`, 1.0.2.

## 1.0.1 - 2026-10-29

- Docs: one reading order (README "Start here", docs/README.md lists every guide), a "Your first change" walk, new guides for accounts and costs, what runs where and troubleshooting, and the deploy README says the deployer is not included yet.
- `make user` puts `backend/src` on the path, so `python -m app.user` finds the project's command instead of failing with "No module named 'app'".

## 1.0.0 - 2026-10-27

- The backend skeleton: a small API with a hello route and a health route.
- The frontend skeleton: a home page that shows the health result of the backend.
- A module is one folder and one registry line in the backend; the hello route is the first module, and a test checks that no code reaches into a module.
- The example module has a page at `/hello` and a manifest that lists everything that belongs to it; a lint rule keeps a module's frontend parts to its own files.
- One API contract: the client types are made from the backend's API description.
- `make new-project NAME=<name>` removes every example module, renames the project, starts the changelog and the progress list again, and runs the gate; the backend tests hold with no module.
- The frontend lockfile resolves vite 8.3.4 (a `pnpm.overrides` floor of ^8.3.3), so the package audit passes again (GHSA-587h-7wmj-h5pm, GHSA-698v-4r3x-3vcv, GHSA-r825-w8mm-5pxw).
- `make readiness`: "Lock files exist" and "Lint and format settings exist" no longer count files under the top `factory/` or under `node_modules/`, `.venv/` or `vendor/`, and they know Go, Rust, Ruby and PHP lock files and golangci settings files.
- The backend has a `COOKIE_SECURE` setting that defaults to `true`; with `APP_ENV=production` a `false` value stops the start with an error naming the setting. Cookies are set and cleared only through `set_cookie` and `clear_cookie` in `core/cookies.py` (`HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure`), and a test refuses `.set_cookie(` or `.delete_cookie(` anywhere else. Upgrade note: a project that tests over plain http sets `COOKIE_SECURE=false` in `.env`. Closes #135.
- Production kit: `deploy/proxy` is a Caddy TLS proxy in its own Compose project (image pinned by digest, no access log, HSTS, the alert route refused, certificates from a public issuer or Caddy's own). The owner starts it once; `deploy/README.md` links it. Closes #136.
- The backend has a database: SQLite through the standard library (`core/db.py`, settings `DATABASE_PATH`, default `data/app.db`, read from the top folder when relative, and `RELEASE`). Numbered SQL files in `backend/src/app/migrations/` are applied at start in order, all pending files in one transaction, each recorded with a SHA-256 in `schema_migrations`; a changed applied file stops the start. A test allows only expanding statements unless the first line is `-- contract: <reason>`. `app.main` builds its app on first use, so importing it makes no file. Upgrade note: code that imported `app.main.app` still works; code that relied on the app being built at import must call `create_app()`. Closes #137.
- Security: `next` and `eslint-config-next` 16.3.8 to 16.4.2 (the lock; fixes GHSA-2464-fhr4-w9xw, GHSA-673q-mjm6-r5xr, GHSA-p3m5-59mp-jv5r) and `opentelemetry-api` 1.45.0 to 1.45.1 (GHSA-xcq7-p3pf-p88h); the backend `exclude-newer` date moves from 2026-10-03 to 2026-10-07 so uv may take 1.45.1. Closes #141.
- The backend answers `GET /health/live` and `GET /health/ready` (database and migrations checked in one 2 s wait; 503 when a check fails); `GET /health` answers like live, now with a `release` field. The request log writes the route template or `unmatched`, never the raw path. Closes #142.
- Unhandled errors in the backend are counted, with no request text: the table `app_errors` (migration `0003_app_errors.sql`, expand-only) holds one row per key `error:<ErrorType>:<METHOD> <route template>` with a count, the first and last time and the release. `services/errors.py` has `error_key`, `record` and `rows_since`; one exception handler in `main.py` counts the error and answers 500 with a fixed body, and a failure to count is logged once by key and never changes the answer. The message, path values, query and body are never stored. Closes #158.
- Production kit: the app's two images (`deploy/backend.Dockerfile`, `deploy/frontend.Dockerfile`: non-root user, base images pinned by digest, a liveness health check, no access log), the app's Compose file for production and the test copy (`deploy/compose.yaml`: images tagged with the release, a data volume with no default, production bound to `127.0.0.1`, rotated logs) and the service file `deploy/service.yaml` (target, owners, targets; `deployer: "off"` until the owner installs the deployer). `deploy/README.md` shows them as tables. Closes #161.
- The backend treats an empty `LOG_LEVEL` as unset (`INFO`), and `.env.example` now sets `LOG_LEVEL=INFO`, so an `app.env` copied from it starts the backend. A test builds the settings from a copy of `.env.example`. Closes #162.
- The test of `factory/scripts/dev.sh` no longer fails when another run of the same test, or a stray `sleep`, is on the machine: its test programs sleep for a length made of the test process number and a random part, and the check for left-over processes looks for exactly that command line. Closes #168.
- Install guide: "After the install" step 3 says to push the default branch to the remote before `git config core.hooksPath .githooks`, and why (#178).
- The backend has the two ops routes. `POST /ops/alerts` takes the log tool's alerts: a body over 1 KB gets 413, then the bearer token (`OBSERVE_ALERT_TOKEN`, compared in constant time; empty means always 401; a refused call is not counted), then the name (a closed list; anything else is counted as `unknown-alert` and gets 400). The time is the backend's own. `GET /ops/feedback` gives the watch the release, the last backup and off-host copy times (from `backups.json` beside the database), the alerts, the last heartbeat, the free disk and the unhandled errors, behind its own token (`FEEDBACK_READ_TOKEN`); the two tokens are not interchangeable and no token is logged. Migration `0002_observe_alerts.sql` (expand-only) holds the alert counts. The frontend does not forward `/api/ops/alerts`, and the backend refuses it when the proxy's forwarding header is present; `make proxy-check` (and `make check`) builds the frontend and tries every spelling against a fake backend. Closes #179.
- Docs only: the guide for large code bases now has its first-month path, what is not solved (issue #140) and what the Kubernetes trials proved; the status page says so. Closes #180.
- zod moves to 4.6.6 in the frontend lock file (GHSA-mrhx-c7xc-m3w5); it comes in through eslint-plugin-react-hooks.
- undici moves to 8.12.2 in the frontend lock file (GHSA-4qv8-2p9j-2685, GHSA-f72v-6w45-q472, GHSA-xjj6-f33q-929c); it comes in through jsdom.
- The status table is brought up to the record: rows 4 (still Roadmap), 5 and 27 say what the Phase 8 and Phase 9 steps built, rows 3, 8, 9, 14 and 18 add what their steps proved, and every number in a row now names the step that holds it (#194).
- Production kit: `deploy/observe` is an optional OpenObserve project of its own, `<service>-observe` (the image pinned by digest, the port on `127.0.0.1` only with `5080` as its default, no default for any password, the app's network or the volume, telemetry off, 30 days kept, `mem_limit: 1g`). Its four alerts (`heartbeat`, `no-data`, `slow-request`, `model-errors`) call the backend's `POST /ops/alerts`; the slow-request limit comes from `deploy/service.yaml`. The owner runs `apply.py`, which makes the ingest user and writes its passcode into `observe.env` (a second run keeps it; a passcode that stops working stops the script instead of being replaced; it deletes only a user it made and refuses the root user), the retention, the destination, the alerts and the dashboard. `query.py` counts rows and refuses a login that can change OpenObserve; with OpenObserve v1.1.0 the README counts rows in the web page. Both print one line when OpenObserve is not reachable, and take plain `http://` only to this host. `apply.py` refuses a root password that breaks OpenObserve's rule (a lowercase and an uppercase letter, a digit and `-` or `_`; only letters, digits, `-` and `_`), makes an ingest login that always meets it, and treats the ingest email without regard to case. `compose.yaml` turns OpenObserve's SSRF checks off (`ZO_SKIP_SSRF_CHECKS`), without which no alert reaches the app on its private network; the README and the guide say what that costs. The guide `docs/guides/observability.md` says what is sent and never sent, the tunnel, when to add a collector, how to keep longer history and how to turn it off. The dashboard's queries use the shape OpenObserve v1.1.0 takes (a filter group and `config.promql_legend`); a list filter is refused with 422. A second `apply.py` run leaves the dashboard alone: it reads OpenObserve's wrapped board, sends back its hash and ignores keys OpenObserve adds. Closes #239.
- Production kit: the watch reads production errors. Each unhandled error the backend counted (`errors` in the feedback) becomes one issue labelled `from-production`, keyed `error:<ErrorType>:<METHOD> <route>`, holding its type, route template, count, first and last time and release, never its message or request text; the noise rules are unchanged. For each error group that is new or has grown, the `read` job asks the error-reading agent (`deploy/watch/triage.py`, the `fast` role, one call, no tools, 30 seconds), a child process that gets only `PATH`, `HOME` and the secrets `APP_MODEL_URL`, `APP_MODEL_NAME` and `APP_MODEL_KEY`. Its answer is kept only when every field is from a closed list (a module name or `unknown`, one of the last 10 commits or none), and the issue then says "Agent's guess (model output, may be wrong)". At most 3 groups a run and 20 a UTC day. Without the model secrets the agent is not run. Part of #240.
- Production kit: the watch. `.github/workflows/watch.yml` runs every 15 minutes (and by hand) and turns production's state into GitHub issues labelled `from-monitor` and assigned to `ALERT_OWNER`: readiness (`health:production`), main not live 30 minutes after its gate (`deploy:not-live`), the last backup and off-host copy older than 26 hours (`backup:old`, `backup:offsite-old`), no heartbeat from the log tool for 45 minutes (`observe:down`), less than 5 GB free (`disk:low`) and the log tool's alerts (`observe:<alert>`). Two jobs: `read` (read rights and the app's read token, `deploy/watch/watch_read.py`) writes `findings.json`; `publish` (`issues: write`, no app secret, `deploy/watch/publish.py`) checks it against a strict schema. One issue per key, at most 10 new a UTC day with an overflow issue, at most one comment per issue a UTC day. With `deployer: "off"` the deploy and backup checks are not run; with `observe: "off"` the alert, heartbeat and disk checks are not. Off until the owner sets the repository variable `WATCH_ENABLED=yes` (`deploy/watch/README.md`). Closes #240.
- Traces, metrics and logs to OpenObserve, with no request text (`core/telemetry.py`, `core/telemetry_filter.py`; `OTEL_EXPORTER_OTLP_ENDPOINT`, on by default in `.env.example`, empty means off): wrapping exporters keep only allow-listed keys with checked values, a caller's trace headers are not read, metrics carry no exemplars, the app never waits for or fails on the exporter, and tests search the whole payload for planted text. `model_span(role, use)` records a project's model calls by role and token counts only; unhandled errors are also counted as `app.errors` by kind and place. New settings `OTEL_SERVICE_NAME`, `OBSERVE_STREAM`, `OBSERVE_INGEST_USER`, `OBSERVE_INGEST_PASSWORD`. certifi goes to 2026.10.19 for the advisory dep_audit reports (allowed by the owner before its seven days). Closes #241.
- The watch: the artifact of an earlier run is used only from this repository's own scheduled or by-hand runs on main; the model address must be https:// or plain http:// to this machine; the job container is pinned by digest; one odd value from production or one bad alert entry no longer stops the checks; an error group the agent did not read stays new, and a re-read with no answer clears the old guess; `publish` runs for the probe even when the `read` probe fails. Closes #244.
- Telemetry: a host's `OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_*` setting (request, response, client, sanitize) can no longer put a header value such as a cookie or `Authorization` on a span in memory: those variables are hidden while the HTTP instrumentation is set up, and its middleware is built at that moment (Starlette builds it at the first request, after the variables would be back). The two functions that hide variables share one module lock, and the docstring says they are safe only at single-threaded startup. Closes #246.
- A fresh project's `make test` no longer fails on two deploy tests that assumed the starter: the service test accepts any valid project name (the starter still says `app`), and the module test accepts no modules. `factory/tests/test_fresh_project.py` now runs both in a fresh copy, so this cannot come back. Closes #248.
- Drill notes: `apply.py` says `no dashboards found at <path>` when the folder next to `--alerts` has none; the observe README says a first install can show a false `observe:no-data` that clears in about 60 minutes; the watch docs name only `python3 -m deploy.watch.watch_read` and say the app address (`APP_FEEDBACK_URL`, `APP_URL`) must be the frontend's. Closes #249.
- The watch: the first run after this deploy may read up to 3 error groups again (files from before this change load as "not read by the agent"); a full page of 100 runs counts the day's agent calls as used. Closes #252.
- A `LICENSE` notice at the top: all rights reserved, no licence is granted yet.
- `make start` takes `STEP=<step>` (required) and writes `Start #<n>`, an empty line and `Step: <step>` in the empty start commit; `CO_AUTHOR="Name <address>"` adds a `Co-Authored-By` trailer, and without it there is none. With no step it stops with one line naming `STEP=`. The progress check accepts such a start commit without an entry for its step. Upgrade note: a script or habit that calls `make start ISSUE=<n> NAME=<name>` must now add `STEP=<step>`. Closes #98.
- `make dev API_PORT=<port> WEB_PORT=<port>` chooses the ports (8000 and 3000 by default), stops with one line when a port is taken, and reads `.env` (only the keys of `.env.example` and the two ports); the README has a "Before you start" list, the install time and a status that matches `docs/STATUS.md`; `docs/glossary.md` explains the inside words.
