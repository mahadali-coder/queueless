# The code skeleton

The starter has a small backend (Python, FastAPI) and a small frontend (TypeScript, Next.js). They are a place to start: a health route (live and ready), and a home page that shows the health result of the backend. The starter also ships one example module with a sample route and a page. `./factory-setup` keeps it by default, as a reference for your first feature, and `make remove-example` removes it once that feature is in; `make new-project` by hand removes it unless you add `KEEP_EXAMPLES=1`. Replace them with your product. The gate (`the-gate.md`) checks both.

## For agents

- Commands: `make test` (the tests), `make dev` (run it), `make api-client` (after a change of a route or a response shape), `make check` (the whole gate).
- A new feature with its own routes is a module: see "A module". Logic goes in a service; a route only reads the request, calls the service and gives the model.
- Write the test first. Where `CHANGELOG_RECORD=on` in `.factory/config.env`, add a changelog entry file for each product change.
- `make new-project` and `make remove-example` delete files. Never run them unless a person asks.
- If the example module is still there, copy its shape for a new feature: its manifest in `examples/<name>/` lists its files.

## Where things go

| Folder | What goes there |
|---|---|
| `backend/src/app/api/` | Routes. A route reads the request, calls a service, and gives the answer. No logic |
| `backend/src/app/services/` | The logic. A service does not know about HTTP |
| `backend/src/app/models/` | The shapes of what goes in and out |
| `backend/src/app/core/` | Settings (`settings.py`), the log (`logging.py`), the database (`db.py`), the migration runner (`migrations.py`) and cookies (`cookies.py`) |
| `backend/src/app/migrations/` | The numbered SQL files that change the database. See "The database and migrations" |
| `backend/src/app/modules/` | A module: a feature in its own folder, `modules/<name>/` with `routes.py`, `service.py` and `models.py`. `modules/registry.py` lists them. The starter ships one example module, described in `examples/`; a new project keeps it as a reference until `make remove-example`. See "A module" below |
| `backend/tests/` | The backend tests (pytest, with Hypothesis for property tests). The tests of a module are in `backend/tests/modules/<name>/` |
| `backend/openapi.json` | The description of the API. Made by `make api-client`; never edited by hand |
| `frontend/app/` | The pages. A page holds little |
| `frontend/components/` | The parts of a page. A component gets what it shows as props and does not fetch. The parts of a module are in `components/<name>/` |
| `frontend/lib/` | Logic and the calls to the backend. No React |
| `frontend/lib/settings.ts` | The only file of the frontend that reads the environment |
| `frontend/lib/api/schema.d.ts` | The types of the API. Made by `make api-client`; never edited by hand |
| `frontend/tests/` | The frontend tests (Vitest); `frontend/tests/e2e/` holds the browser test. The tests of a module are in `tests/modules/<name>/` |
| `examples/` | One folder per example module: its `manifest.yaml` (the list of everything that belongs to it) and its README. Once the example is removed (`make remove-example`, or `make new-project` without `KEEP_EXAMPLES=1`) it holds only its own `README.md` |
| `CHANGELOG.md`, `changelog.d/` | One file per change in `changelog.d/`, and the released versions |

The rules for the layers are in `docs/guides/architecture-rules.md` (rules 5 to 9) and in `backend/AGENTS.md` and `frontend/AGENTS.md`.

## The five commands

| Command | What it does |
|---|---|
| `make dev` | Starts the backend (port 8000) and the frontend (port 3000) together. Ctrl-C stops both. `make dev API_PORT=<port> WEB_PORT=<port>` uses other ports |
| `make test` | Runs the tests of the backend and the frontend. It runs no browser test and no coverage rule, and its last line says the floor of changed lines was not checked. `FACTORY_BASE=origin/main make test` runs both, as `make check` does |
| `make api-client` | Makes `backend/openapi.json` and `frontend/lib/api/schema.d.ts` again |
| `make check` | The full gate. See `the-gate.md` |
| `make check-changed` | Fast feedback while you work: lint, type check and only the tests the change can affect. Never instead of `make check`. See `the-gate.md` |
| `make mutation` | Changes the backend services in small ways to see if the tests notice. Advice only |

### Running it

`make dev` is one script, `factory/scripts/dev.sh`. It starts both programs, and Ctrl-C stops both with everything they started. Both listen on this machine only (`127.0.0.1`), so another machine on your network cannot reach them. If one stops on its own, the script stops the other one and ends with exit 1.

Ports: `API_PORT` (default 8000) and `WEB_PORT` (default 3000), for example `make dev API_PORT=8100 WEB_PORT=3100`. The frontend's proxy follows `API_PORT`: the script sets `API_URL` to the backend it starts. Before it starts anything, it checks both ports. It first refuses two equal ports. When one is taken (on IPv4 or IPv6), it prints one line that names the port and how to choose another, and ends with exit 1.

Settings: the script reads `.env` in the top folder first, when it is there. Each line is `KEY=VALUE`, read as plain text. Comments, empty lines and lines with an empty value are skipped. Only the keys named in `.env.example`, and `API_PORT` and `WEB_PORT`, are taken. Any other key (for example `BASH_ENV`, `PATH` or `DEV_BACKEND_CMD`) is skipped, with a line that names it. Write values without quotes: quotes are kept as part of the value. A value already in your environment wins. The `OTEL_EXPORTER_OTLP_ENDPOINT` of `.env.example` works only inside Docker: set it in the host's app settings, not for `make dev`. The installer's `.env` leaves it empty.

The web server's own access log is switched off, because it would print the query of a request, and a query may hold personal text. The backend writes its own log line: one JSON object per line, with the path and without the query.

The browser test uses its own ports, not those of `make dev` (8000 and 3000 by default): free ones that the gate chooses, 8010 and 3010 when those are free (see `the-gate.md`), so it can run while `make dev` runs. That pairing was not tried: not verified. Before it builds the frontend it removes the folder `.next/dev/types` of the frontend, the types the dev server left: they name every page the dev server saw, and a page deleted since then would fail the build. The dev server makes them again.

### Settings

| Setting | Read by | Meaning |
|---|---|---|
| `APP_ENV` | `backend/src/app/core/settings.py` | Where the app runs. Default `dev` |
| `LOG_LEVEL` | the same file | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. Default `INFO` |
| `DATABASE_PATH` | the same file | The database file. Default `data/app.db`. A relative path is read from the top folder of the repository, not from the folder the app was started in |
| `RELEASE` | the same file | The release that runs, set by the deployer. Default empty |
| `OBSERVE_ALERT_TOKEN` | `backend/src/app/core/settings.py` | The bearer token the log tool's alerts send to `POST /ops/alerts`. Default empty: the route answers 401 to every call |
| `FEEDBACK_READ_TOKEN` | the same file | The bearer token the watch sends to `GET /ops/feedback`. Default empty: the route answers 401 to every call. Not the same token as the one above; neither opens the other's route |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `backend/src/app/core/settings.py` | Where traces, metrics and logs go (OpenObserve's OTLP address, `/v1/traces` and the others are added). `.env.example` has `http://openobserve:5080/api/default`; empty means off, and no thread is started. What may be sent: `docs/guides/data-rules.md`, "Production" |
| `OTEL_SERVICE_NAME` | the same file | The service name in every item. Default `app`. A value that is not a short plain name stops the start |
| `OBSERVE_STREAM` | the same file | The OpenObserve stream of the traces and logs: lowercase letters, digits and `_`. Default `app`. Any other value stops the start |
| `OBSERVE_INGEST_USER`, `OBSERVE_INGEST_PASSWORD` | the same file | The ingest user's name and passcode, sent as a Basic header. Default empty: no header. Never logged |
| `API_URL` | `frontend/lib/settings.ts` | Where the backend is. Default `http://127.0.0.1:8000`. `make dev` sets it from `API_PORT` |
| `COOKIE_SECURE` | `backend/src/app/core/settings.py` | `true` (also when empty) or `false`. Default `true`. Any other value stops the start. With `APP_ENV=production`, `false` also stops the start: `COOKIE_SECURE must be true when APP_ENV is production` |

Every cookie is set and cleared only through `set_cookie` and `clear_cookie` in `backend/src/app/core/cookies.py` (`HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` from the setting). A test refuses `.set_cookie(` and `.delete_cookie(` anywhere else in `backend/src/`.

The frontend reaches the backend through a rewrite: a request to `/api/*` goes to `API_URL`. A bad `LOG_LEVEL` stops the start of the backend and names the setting. An `API_URL` that is not an http or https link stops the frontend the same way. `APP_ENV`, `DATABASE_PATH` and `RELEASE` take any value; an empty `DATABASE_PATH` or `LOG_LEVEL` means the default. Only these two files read the environment.

### make user

`make user EMAIL=<email> [ROLE=<role>] [PARENT=<email>]` makes an account and prints its new password. The starter has no accounts, so the project writes the command; the target and its contract are the same in every branch:

- The command is the file `user.py` in `backend/src/app/` (no project has it until it writes it). The target runs it as `python -m app.user` with the backend's packages and `backend/src` on the path (before any `PYTHONPATH` you set), from the top folder of the repository (so a relative database path means the same file as for the server). Without that file the target stops with exit 2 and says what to add.
- It reads three values from the environment: `NEW_USER_EMAIL`, `NEW_USER_ROLE` and `NEW_USER_PARENT` (an account the new one belongs to). A value that was not given is empty. Only values given on the make command line count: an `EMAIL` set in your shell is not used, and with no `EMAIL` the target stops with exit 2.
- It prints the new password alone on the last line of its standard output, once, and nowhere else. A refusal goes to standard error with an exit code other than 0.

## The database and migrations

The backend has one SQLite database, through Python's standard library: the file at `DATABASE_PATH` (default `data/app.db`, which git ignores). `app.core.db.connect()` opens it and makes its folder and file when they are missing; `open_existing()` opens it only if it is there, for checks that must never make a file. Both switch foreign keys on and wait up to 5 seconds for a lock. A project on another database replaces `core/db.py`.

The file is made when the app is built, never on import. `create_app()` applies the migrations before it returns; `app.main` has no `app = create_app()` line, and `app.main.app` is built on first use, so `uvicorn app.main:app` works as before. `python -m app.openapi` builds its app on a database in a temporary folder. The backend tests give each test its own database in a temporary folder (`backend/tests/conftest.py`).

**A migration** is a file in `backend/src/app/migrations/` named `<4 digits>_<lowercase words>.sql`, for example `0002_notes.sql` (the form is `FILE_FORM` in `core/migrations.py`). At each start the files are applied in the order of their numbers. All files not applied yet run in one transaction, each with its row in the table `schema_migrations` (number, file name, SHA-256 of the file, time). If one file fails, the start stops with its name and nothing of that start stays: no table and no row of any of those files. So a file may not hold a transaction statement (`BEGIN`, `COMMIT`, `END`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`); the start refuses it. Two processes that start at once apply each file once. A bad file name or a number used twice stops the start. `0001_start.sql` makes nothing; it is there so the ledger works from the first start.

**Expand only.** The way back to the previous release must keep working on the new database, so a migration only adds. The test `test_every_migration_of_the_template_is_expand_only_or_contract` allows only these statements: `CREATE TABLE`, `CREATE [UNIQUE] INDEX` (each with or without `IF NOT EXISTS`), `ALTER TABLE … ADD COLUMN …` (but not `NOT NULL` without a `DEFAULT`) and `INSERT INTO`. It refuses everything else, for example an `INSERT … ON CONFLICT … DO UPDATE`, `DROP TABLE`, `ALTER TABLE … RENAME`, `ALTER TABLE … DROP COLUMN`, `UPDATE` and `DELETE`.

**A contract file** is a file whose first line is `-- contract: <reason>`. It may do more than add, and the test lets it through. It means there is no way back across it: the old release cannot run on the new database. The deployer never goes back across one (`--undo` answers `contract-migration`, and a failed switch across one stops as `blocked`); to go back, restore the backup made before the deploy. Inside the transaction `PRAGMA foreign_keys = OFF` does nothing, and foreign keys are on: a contract file that rebuilds a table must not `DROP` a table that other rows point to with `ON DELETE CASCADE`. The deployer also treats a new file that breaks the rule as a contract, even without the line. Prefer two releases: first add the new thing and stop using the old one, then remove the old one in a contract file.

**Never edit an applied file.** The start compares each applied file with the SHA-256 in its row, and a changed file stops the start with its name. Add a new file instead.

**Old code names its columns in every `INSERT`.** An `INSERT` without a list of columns breaks as soon as a later migration adds a column, and the release before it runs on that database after a way back. So write `INSERT INTO notes (body) VALUES (?)`, never `INSERT INTO notes VALUES (?)`.

An older release ignores the rows of newer files in `schema_migrations`, so it starts after a way back.

## Health and the request log

- `GET /health/live` answers `{"status": "ok", "release": ...}` while the process runs; `release` is the `RELEASE` setting, or `dev`. `GET /health` answers the same, so the home page and old probes keep working. Use live for "restart me if this fails".
- `GET /health/ready` also asks the database: `checks.database` is a `SELECT` on `schema_migrations` through `open_existing` (a missing file fails and is never made), and `checks.migrations` is `ok` when no migration file is pending. Both run in one worker thread and are waited on for 2 seconds as a whole; a timeout fails both. Any failed check gives status 503 and `"status": "failed"`. It makes no model call and no outside call. Use ready for "send traffic here".
- The request log writes the matched route template (`/items/{name}`), or `unmatched` when no route matched. The raw path and the query never reach a log line, because they may hold names or other private words.

## The ops routes

Two routes serve the production kit (`api/ops.py`, `services/ops.py`). Each has its own token, compared in constant time; an empty setting means 401 always, and no token is ever logged. Make one with `openssl rand -hex 32`.

- `POST /ops/alerts` takes the log tool's alerts, as `{"alert": "<name>"}`. The order is: a body over 1 KB gets 413; then the token (401, and the call is not counted); then the name. A name outside the closed list (`heartbeat`, `no-data`, `slow-request`, `model-errors`) is counted as `unknown-alert` and gets 400; a good name gets 204. The time kept is the backend's own. The frontend does not forward this route (`/api/ops/alerts` gets 404), and the backend also refuses a request that carries the proxy's `X-Forwarded-Host` header. `make proxy-check` (also part of `make check`) builds the frontend and tries every spelling of the path against a fake backend.
- `GET /ops/feedback` gives the watch the release, `last_backup_at` and `last_offsite_at` (from `backups.json` beside the database file; `null` when missing or unreadable), the alert counts, `observe_heartbeat_at`, `disk_free_bytes` (free space of the database's disk; `null` on error) and `errors` (unhandled errors by key, newest first, at most 200).

## Add a route

The API is described once. The backend prints the description, and the frontend types are made from it. Follow the steps in this order.

1. **Write the test** in `backend/tests/`, for example `test_orders.py`. Run `make test` and see it fail.
2. **Write the shape** of the answer in `backend/src/app/models/`.
3. **Write the logic** in `backend/src/app/services/`. It takes plain values and gives plain values.
4. **Write the route** in `backend/src/app/api/`. It reads the request, calls the service and gives the model. Add it to the app with `app.include_router(...)` in `backend/src/app/main.py`. These steps are for a single route of the app's core, like `/health`. A new feature with its own routes is a module: see "A module" (the same rule is in `backend/AGENTS.md`).
5. **Run `make api-client`.** It writes `backend/openapi.json` and `frontend/lib/api/schema.d.ts`.
6. **Test that the description names the route**, as `test_it_names_the_health_route` in `backend/tests/test_openapi.py` does for `/health`.
7. **Commit the code and the two made files together.** `make check` fails while the two files are out of date.
8. **Add the changelog entry** (where `CHANGELOG_RECORD=on` in `.factory/config.env`): add a file `changelog.d/<issue>-<short-name>.md` with one line that starts with `- `.

## A module

A module is a feature that lives in a few known places, so it can be added or taken away as a whole. It has a backend half, a frontend half (optional) and a manifest.

A new project keeps the example module by default, so the first feature has working code to copy: its manifest, `examples/<name>/manifest.yaml`, lists its files. When your first feature is in, `make remove-example` removes it (see "Remove the example module").

### The backend half

- The folder is `backend/src/app/modules/<name>/`, with an empty `__init__.py`, `routes.py` (the router), `service.py` (the logic) and `models.py` (the shapes). Inside it, `routes.py` calls `service.py` and `service.py` imports no route, as rules 5 and 6 say for the layers.
- Its tests are in `backend/tests/modules/<name>/`. Name the files `test_<name>_routes.py` and `test_<name>_service.py`. The test folders have no `__init__.py`, so pytest keys a file by its bare name: two files with the same name in two modules stop the collection ("import file mismatch"). This was tried in a scratch copy. The other way out, an `__init__.py` in each folder, turns the folder name into a package name that may clash with a library, so the name rule is the simpler one.
- It is switched on in `backend/src/app/modules/registry.py` by two lines: `from app.modules.<name> import routes as <name>` and, in the list, `        <name>.router,`. `main.py` includes every router of that list.
- Nothing outside the folder imports the module, apart from that one line. A module imports no other module. This is rule 9, and `backend/tests/test_boundaries.py` reads every import with `ast` and names the file and the line of a breach. It is the only check of the rule for the backend. It sees written imports only. It does not see a name built from strings at run time, `importlib` or `__import__`, or `from app import modules` followed by `modules.<name>`.
- A registry line for a folder that is gone stops the app at the import and names the module. There is no "skip a missing module" path, on purpose.
- `make mutation` also changes `service.py` of each module.

### The frontend half

- The page is `frontend/app/(<name>)/<name>/page.tsx`. The folder `(<name>)` is a Next.js route group: it is not part of the address, so the address is `/<name>`. The group is what marks the module; the lint rule below reads the groups.
- The parts are in `frontend/components/<name>/`: a component that gets what it shows as props, and the call to the backend, which uses `apiClient()`. The tests are in `frontend/tests/modules/<name>/`, and the browser test is `frontend/tests/e2e/<name>.spec.ts`.
- No shared file changes for a module: no link from the home page, nothing in `lib/`. Run `make api-client` when the module adds a route, and commit the two made files.
- ESLint (`frontend/eslint.config.mjs`) allows only a module's own files (`components/<name>/`, `app/(<name>)/`, `tests/modules/<name>/`) to import its components or its page. A second module needs no entry: the rule reads the route groups of `frontend/app/`. Every route group in `frontend/app/` gets the rule, whatever its name. A module with no page has no route group, so it has no frontend rule.

### The manifest

`examples/<name>/manifest.yaml` lists everything that belongs to the module, so one command can remove it. `factory/scripts/manifest.py` reads it (`manifest.py check` prints each problem). The keys, all required:

| Key | Meaning |
|---|---|
| `name` | The name of the module (not a reserved name, see below): the letters a-z, digits and `_`, starting with a letter (no `-`). It must be the name of the folder `examples/<name>/` |
| `paths` | The files and folders of the module, from the top of the repository. Each must be exactly one of six places, with the module's name: `backend/src/app/modules/<name>`, `backend/tests/modules/<name>`, `frontend/app/(<name>)`, `frontend/components/<name>`, `frontend/tests/modules/<name>` and `frontend/tests/e2e/<name>.spec.ts`. The text is compared as it is written (case counts), after `./` and doubled or trailing slashes are removed. A link at or on the way to a place is refused. Each must exist and be listed once. `Manifest.paths` holds the normalised text (`./x`, `x/` and `x//y` become `x`): whoever deletes the paths of a module must delete those |
| `registry` | `null` (a module with no backend half), or `file` (exactly `backend/src/app/modules/registry.py`) with `lines`: exactly two lines, `from app.modules.<name> import routes as <name>` and `        <name>.router,` (eight spaces), each once in the file. Any other line, or a missing one, is a problem |
| `backend_dependency_group` | `null`, or exactly the name of the module: a group of `backend/pyproject.toml` that only this module needs. A group with any other name is refused |
| `frontend_packages` | Packages of `frontend/package.json` that only this module needs. A package is refused when any tracked file under `frontend/` outside the module's paths (except `package.json` and `pnpm-lock.yaml`) holds its name in quotes, as in `"pkg"` or `'pkg/sub'`. The problem names the package and the first such file |
| `settings` | Names of lines in `.env.example` (`NAME=`) that only this module needs. Each starts with the name of the module in capitals and `_` (module `orders`: `ORDERS_...`). A setting is also refused when any tracked file outside the module's paths and `examples/<name>/`, other than `.env.example`, holds its name as a whole word (not inside a longer name). The problem names the setting and the first such file |

`make check` tests only the manifests shipped in `examples/`, through the factory tests. A person checks their own with `uv run --project factory python factory/scripts/manifest.py check`, which reads every manifest and prints each problem (it ends with exit 2 if there is one). Nothing runs it for you.

Reserved names: `e2e`, `registry`, `modules`, `home`, `dev`.

`load` refuses these names, because the name is a shared folder, file or group (`home` is the browser test of the home page, `dev` the shared dependency group).

What the checks are: a net, not a proof. They catch the common mistakes and have known gaps.

- A shared package that no file names in quotes (for example one used only through a command, or by the framework) is not seen.
- A package named in a file outside `frontend/`, a setting named in a file that is not tracked, and a name built from parts are not seen.
- A comment line above a setting in `.env.example` is not removed with the setting. If it names the module, remove it by hand.
- Two modules whose names start alike share a settings prefix (`api` and `api_v2` both own `API_...`).
- A module named like a shared folder under `frontend/components/`, or like a shared browser test, would list it.

What `make new-project` and `make remove-example` do with a manifest: they delete exactly the normalised `paths`, remove the registry lines, the group, the packages and the settings, and delete `examples/<name>/` and the module's spec `docs/specs/<name>.md` when there is one. See "Start a real project" and "Remove the example module".

The real safety is not these checks. It is that the reset starts only on a clean git tree, prints every path and every line before it removes it, and leaves git as the undo (`git reset --hard && git clean -fd`). The manifest checks are a net, not a proof: a manifest is also a file of the project, read in review like code.

The word of a module (its name) stands only in its own files: those in `paths`, in `examples/<name>/`, its spec `docs/specs/<name>.md`, the registry, `backend/openapi.json`, `frontend/lib/api/schema.d.ts` and `CHANGELOG.md`. A shared file may also hold it where the manifest names a line there: `.env.example` for a setting, `backend/pyproject.toml` and `backend/uv.lock` for a dependency group, `frontend/package.json` and `frontend/pnpm-lock.yaml` for a package. A test of `factory/tests/test_manifest.py` checks the contents with `git grep -il` and the file names with `git ls-files`. In the shared text write "a module" or `<name>`.

### Add a module

1. Pick a name: the letters a-z, digits and `_`, starting with a letter. It is a Python package and a folder, so it is a Python name and has no `-`. Write the backend tests in `backend/tests/modules/<name>/` (`test_<name>_routes.py`, `test_<name>_service.py`) and see them fail.
2. Write `models.py`, `service.py` and `routes.py` in `backend/src/app/modules/<name>/`, with an empty `__init__.py`.
3. Add the two registry lines to `backend/src/app/modules/registry.py`.
4. Run `make api-client` and commit the two made files with the code.
5. For a page: write the tests in `frontend/tests/modules/<name>/`, the parts in `frontend/components/<name>/`, and the page in `frontend/app/(<name>)/<name>/page.tsx`. Add a browser test, `frontend/tests/e2e/<name>.spec.ts`.
6. Write `examples/<name>/manifest.yaml` with every path, the two registry lines, and any group, package or setting the module added. Run `uv run --project factory python factory/scripts/manifest.py check`: it prints nothing when the manifest is right.
7. Where `CHANGELOG_RECORD=on` in `.factory/config.env`, add the changelog entry (a file `changelog.d/<issue>-<short-name>.md` with one line that starts with `- `). Run `make check`.

If the example module is still there, it has a README in its folder under `examples/`. To see the shape, read the files it lists.

### Remove the example module

`make remove-example` removes every example module that `examples/*/manifest.yaml` lists, the way step 1 of the reset below does, then runs `make api-client`, `uv lock --project backend`, and `pnpm install --lockfile-only` when a frontend package was removed. It prints every path and every line it removes. It starts only on a clean tree, with the same checks as the reset (a dirty tree prints the cause and changes nothing). It never commits: it prints what changed and the next step, `git add -A && git commit -m "Remove the example module"` (with `-m "Step: <your step ID>"` only where `STEP_RECORD=on`). If a step fails it stops with the undo line, `git reset --hard && git clean -fd`. With no manifest left it says `No example module to remove.` and changes nothing.

## Start a real project

Before it, run `./install.sh` in this clone, once. It installs the tools, the frontend packages and the git hooks, which `make new-project` and your first commit need. On a machine that has the tools already, `make setup` installs the frontend packages and the git hooks.

`make new-project NAME=<name>` turns the starter into your own project. **It deletes files.** `NAME` is 3 to 40 characters: the letters a-z, digits and `-`, starting with a letter and not ending with `-`. Give it on the command line; a `NAME` in the environment does not count. Add `KEEP_EXAMPLES=1` (on the command line too) to keep the example modules as a reference: step 1 then removes nothing, and everything else runs the same. `./factory-setup` asks which you want, with keep as the default, and runs the reset without step 6's gate: its first push runs `make check` itself before it pushes.

`./factory-setup` starts the project on a **fresh history** by default: its first commit is the root of a new history that holds the whole project, the starter's step IDs and step files are left out (their commits are not in this history), the first commit has no step ID (a project links its work by the issue number), and `.factory/installed.json` records the factory layer so that `factory/install --upgrade` brings later versions (`upgrade.md`). With `./factory-setup --new <name> --keep-history` it keeps the starter's history instead, as the steps by hand below do. See `setup.md`, "Fresh or kept history".

It starts only when the tree is clean: you are in the top folder of a git work tree, `git status --porcelain` prints nothing (a new file that git does not know counts as not clean), every manifest loads and passes the checks above, and git can bring back everything the run deletes.

- For each path a manifest lists and for the folder `examples/<name>/` that means three things. Git tracks it, and no untracked file is inside.
- No git repository of its own is inside: a path that git holds as one entry for a repository (a submodule) stops the run, and so does a folder or file named `.git` anywhere inside, in a cache folder too. The parent repository does not hold the history, the ignored files or the changes of such a repository.
- No file inside has the skip-worktree or the assume-unchanged flag of git: git does not look at such a file, so its local text shows in no status and the undo would not bring it back.
- The same flag also stops the run on a file the run writes: the registry, `backend/pyproject.toml`, `frontend/package.json`, `.env.example`, `README.md`, `CHANGELOG.md`, `progress/step-index.txt`, the two lock files and the two files of `make api-client`.
- The status question also asks about submodules (`--ignore-submodules=none`), so a setting that hides a changed submodule does not hide it here.
- A listed folder may hold ignored files only if they are cache files (`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `.hypothesis`, `.next`, `node_modules`, `coverage`, `mutants`): the rule is any file below a folder with one of these names, so a file you put there goes too, and the run names it (up to 10 names for each listed path) before it deletes: the undo does not bring back an ignored file, so any other one (a `.env`, a note) stops the run, and you move it away first.

If one of these fails, it prints the cause and changes nothing.

The steps, in this order. Each is printed before it runs, and so is every path and every line it removes (a line of a file is printed with `-` before the file is written, a new one with `+`):

1. **Remove the example modules**. For each manifest in `examples/`: its two registry lines, its dependency group, its frontend packages, its settings in `.env.example`, its `paths`, the folder `examples/<name>/`, and its spec `docs/specs/<name>.md` when there is one. `examples/README.md` and the other specs stay. With `KEEP_EXAMPLES=1` (`--keep-examples`) this step prints `kept (--keep-examples)` and removes nothing. A link is never followed: a listed path that is a link stops the run, and a link inside a listed folder goes with the folder while its target stays.
2. **Make the API description again**. `make api-client`; with no module the description holds only `/health`.
3. **Rename the project**. `name = "<name>-backend"` in `backend/pyproject.toml`, `"name": "<name>-frontend"` in `frontend/package.json`, and the first line of `README.md` becomes `# <name>`. Then the lock files are made again (`uv lock --project backend`, and `pnpm install --lockfile-only` when a frontend package was removed).
4. **Start the changelog**. The head lines stay, then `## Unreleased` with one line: `- The project <name> was started from the factory starter.` A released version, if there is one, stays: the changelog rule does not let it change. The starter's entry files in `changelog.d/` are deleted; its `README.md` stays.
5. **Start the progress list**. The starter's step files in `progress/steps/` stay, for the same reason as below. In `progress/step-index.txt` the starter's step IDs move below one comment line, `# The starter's own steps (kept, ...). Do not add steps here: each step is a file in progress/steps/<step ID>.md.`, and stay there: a merge of starter updates into the project brings commits with the starter's step IDs, and the progress check must still find them. A second run removes only the IDs above that line (the line as an earlier run wrote it is still recognised). `progress/PROGRESS.md` is already the template: each step's entry goes in its own file in `progress/steps/`.
6. **Run the gate**. `make check` (`--no-check` skips it and prints `skipped (--no-check)`; `./factory-setup` uses that). It takes about 18 minutes on our machine when the factory's own tests run one after another; a machine with four or more spare cores runs them in parallel and takes much less (see "The factory's own tests in parallel" in `the-gate.md`). Before the first push the base is the starter's `main`, so the factory's own tests run too. A `make check` right after it takes as long again.

If a step fails, everything stops, the message of that step is printed, and so is `Stopped. To undo: git reset --hard && git clean -fd`. The script never runs `git reset`, `git clean`, `git add` or `git commit` itself: it changes files, and you commit. The undo is yours to run. It puts the tracked files back, but `git clean -fd` also deletes any new file you made after the run, and ignored files do not come back. After a good run the changes are not committed. The last lines of the run are the undo line and then a block `Next:` with the steps below.

### Left to do by hand

The issue board is also yours to set up, once: see `issues-and-board.md`. It needs a secret and a few clicks that are not in git, so it is not one of the numbered steps.

By hand, the history of the starter is kept: you commit the result of the run on top of it. The commits of the starter end with the starter's `Step:` lines; the run sets `STEP_RECORD=off` and `CHANGELOG_RECORD=off` in `.factory/config.env`, so a project needs no step ID and no changelog file per change (turn either `on` to keep them, as the starter does). `./factory-setup --keep-history` does the steps below for you (without the flag it makes a fresh history, above). By hand, because the script never runs a git command that writes:

1. Look at what the run changed: `git status`.
2. `make setup`, if `./install.sh` did not run in this clone. It installs the frontend packages and points git at the hooks in `.githooks/`; without them your commits are not checked.
3. `git add -A`
4. `git commit -m "Start <name> from the factory starter"`, with the name of your project. The check at commit runs (lint, type check, secret scan).
5. `git remote rename origin starter`. The starter stays as a remote, so you can merge its updates later.
6. `git remote add origin <address of your repository>`
7. `CHECK_BASE= git push -u origin main`. The check before a push (the pre-push hook) runs the fast stage of the gate, or the whole gate where `PRE_PUSH_STAGE=full`; CI checks the push to main in full. There is no `origin/main` before the first push, so the gate has no base; with an empty base (`CHECK_BASE=`) it checks the whole history. After the push `origin/main` is there, and `make check` needs nothing in front of it.

Then: rewrite `README.md` (it still holds the starter's text after the first line), write your docs from `docs/template/`, set the owners in `CODEOWNERS`, and write a first module of your own (see "Add a module").

With `STEP_RECORD=on`, the progress check finds the starter's step IDs because the run keeps them below the comment line in `progress/step-index.txt` (step 5 of the run above). This is the normal case: do not delete them. If they are gone, the progress check fails whenever the whole history is checked (the first push to a new repository in CI, or a run with an empty base, `CHECK_BASE=`), and prints `step <ID> has no entry` for each. Not verified: a whole-history check of a kept history on GitHub.

Not verified: the first push to a repository on GitHub, and the run of CI on it. The steps were followed on one machine with a bare repository as the remote.

To try it on a copy: `uv run --project factory python factory/scripts/new_project.py --name <name> --root <folder>` (`--no-check` skips the final gate; `make` does not offer it).

## Add a page

1. **Write the test** in `frontend/tests/` (Vitest). See it fail. Let it import the page too: a new product file that no test imports counts as not covered.
2. **Write the call** in `frontend/lib/`. Use `apiClient()` from `frontend/lib/api/client.ts`: its types come from the contract, so a wrong path or a wrong shape does not compile. If the backend route is new, add it first (above) and run `make api-client`.
3. **Write the component** in `frontend/components/`. It gets what it shows as props.
4. **Write the page** in `frontend/app/<name>/page.tsx` (the file must be named `page.tsx`; the folder name is the address). It calls `lib/` and shows the component.
5. **Add the changelog entry** (where `CHANGELOG_RECORD=on` in `.factory/config.env`): add a file `changelog.d/<issue>-<short-name>.md` with one line that starts with `- `.

For a page that a person uses, add a step to the browser test in `frontend/tests/e2e/`.

## The changelog rule

`CHANGELOG.md` has a title, then `## Unreleased` as its first heading, and then the released versions, newest first. A released version is a heading `## <major>.<minor>.<patch> - <YYYY-MM-DD>`.

- Where `CHANGELOG_RECORD=on` in `.factory/config.env` (the starter; a project has it off unless it turns it on), a change to the product (everything under `backend/src/`, any file under a folder of the frontend that is not a test or a built folder, and the source files at the top of `frontend/` other than these six files, the settings files: `next.config.ts`, `vitest.config.ts`, `playwright.config.ts`, `eslint.config.mjs`, `vitest.setup.ts`, `next-env.d.ts`; not the generated `schema.d.ts`; `needs_changelog` in `product_paths.py`, see `the-gate.md`) needs a new entry file `changelog.d/<issue>-<short-name>.md` (the issue number, then lowercase words joined by `-`, for example `42-login-page.md`) that holds one line, and the line starts with `- ` followed by text. One file per change, so two pull requests never edit the same line. A new line under `Unreleased` still counts, as before.
- Only an added file counts: editing or renaming another change's entry does not. An entry file that is empty, holds more than one line, does not start with `- ` and text, has another name, or is a link fails the rule. Deleting an entry file fails too, unless the change is a release that moves its line under the new version (`make changelog-release`). A new file counts before you `git add` it.
- A released section may never change.
- The rule runs in the full gate only. With no base to compare to, it is not run, and the gate says so in one line. See `the-gate.md`.

The version is only in `CHANGELOG.md`. `backend/pyproject.toml` and `frontend/package.json` hold `0.0.0`, and nobody keeps them in step.

## The release job

The workflow `.github/workflows/release.yml` makes a GitHub release and its tag `v<version>`.

- **After main's gate.** Where the repository variable `FACTORY_RELEASE` is `on` (the starter's own repository), it starts when `factory-check` of a push to `main` completes. It releases the version in `factory/VERSION` only when that commit changes `factory/VERSION` (or the record of its control files, see [releasing.md](releasing.md)) and the version has no tag yet, only when that run ended in success, and only when that record fits the commit. The notes are the version's sections of both changelogs, under `## Product` and `## Factory`. Otherwise no tag, and one line says why. A run for a pull request or for a fork never counts.
- **By hand** (`workflow_dispatch`), on `main` only: a re-run of the above for `main`'s HEAD, which must itself change `factory/VERSION` where `FACTORY_RELEASE` is `on` (otherwise no tag, in one line); or a project's own release, which takes the newest version in `CHANGELOG.md`. Each commit has its own concurrency group, so a newer run never cancels a waiting one.
- Either way it asks GitHub that every `factory-check` run of the commit ended in success, and whether the tag `v<version>` exists; it stops if it does or if GitHub gives no clear answer.
- The decision (`factory/scripts/release_plan.py`) runs with no token; only the last step holds the token, which may write contents (the tag and the release) and read the checks.
- It always runs on GitHub's own machine (`ubuntu-24.04`, which has `gh`), never on a runner of your own (`CI_RUNNER`), so the write token never reaches a machine that also runs pull requests' code.
- To release the starter: `make release VERSION=x.y.z` (with `STEP=<step>` only where `STEP_RECORD=on`), a pull request `Release x.y.z`, merge. See [releasing.md](releasing.md). A project: run `make changelog-release VERSION=x.y.z`. It moves the lines under `Unreleased` and then every entry file of `changelog.d/` (in the order of the file names) under a new heading `## x.y.z - <today>`, and deletes the entry files. With nothing to release it changes nothing. Merge that, then start the job on main.

Not verified:

- The automatic start after `factory-check` was not run on GitHub yet; its conditions are tested on fixture repositories (`factory/tests/test_ci_files.py`).
- That it can write a tag and a release: its one run by hand (27 Oct 2026, on the self-hosted runner, which had no `gh`) failed before that step; the releases so far were made by hand.
- Its "only on main" guard is the job's condition and a check that the commit is on `origin/main`. The real guard is to protect the main branch (`factory/scripts/protect-main.sh`), and that is not set in the starter.

## Mutation testing

`make mutation` uses `mutmut`. It changes the code in `backend/src/app/services/` and the `service.py` of each module in small ways (for example `+` becomes `-`) and runs the backend tests on each change. A change the tests do not notice "survived", and it is listed.

`mutmut` changes only the code inside functions. When no `.py` file below `backend/src/app/services/` and no `service.py` of a module holds a function (a line that starts with `def` or `async def`), as in a project right after `make new-project`, the command prints `mutation: there is no service code to change yet` and ends with exit 0; `mutmut` is not started. When there is a function but no test runs it, `mutmut` itself stops with exit 1 ("could not find any test case for any mutant"): write the test.

It was measured once, in one run on one machine, on the starter as it ships, with its example module: 11 changes, 10 caught, 1 survived, 5.2 seconds. The numbers change with the code. It reports and never blocks: it is part of no check. The workflow `.github/workflows/mutation.yml` runs it every week and by hand. That workflow was not run on GitHub: not verified.

## Limits

- Not verified: `make dev` on its own ports (8000 and 3000) and Ctrl-C typed by a person were not seen on a screen. The tests of `dev.sh` use stand-in commands. The script was run once with its real commands on two other ports: both answered on `localhost`, and neither on the machine's network address.
- Not verified: the browser test and `make dev` at the same time.
- Not verified: the release job (see above), and the weekly mutation workflow.
- macOS needs no system packages for the browser: the browser test passed on one Mac (Apple chip) in `make check`. On Linux, `./install.sh` asks once for administrator rights to run Playwright's own command; as root it asks nothing. `make doctor` starts the browser for a moment, and tells you to run `./install.sh` if it cannot start. This was tried as a normal user on an empty Ubuntu 24.04, and as root in CI.
- ESLint and the TypeScript compiler come from the change's own lock file, and from the lint step on, programs of the change run inside the gate. The coverage rule trusts the coverage settings of the change. The contract check proves only that the committed files are what this code makes. See "Limits" in `the-gate.md`.
- The package audit accepts one advisory until 2027-01-10. See `the-gate.md`.
- A pull request that adds a product part or a new rule is not judged by it in CI until it is on main. A change to a lint or type setting goes in a pull request of its own. See `the-gate.md`.
- Both checks of the module boundary are files of the change itself. The backend check is a test file, `backend/tests/test_boundaries.py`, and an `eslint-disable` comment switches the frontend rule off in one file. So a change can weaken either check, and a reviewer must see it.
- The architecture rules 5 to 8 were written but the architecture checker was not tried with them.
- Package versions are at least seven days old (`exclude-newer`, `minimumReleaseAge`). The frontend allows no package install script. It uses TypeScript 6 and ESLint 9, because the lint packages refuse the newer major versions.
