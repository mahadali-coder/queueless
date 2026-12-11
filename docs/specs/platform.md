# Platform

What every part of the backend stands on: the settings, the request log, the database and its migrations, cookies, the module registry, the module rules and the API description. Code: `backend/src/app/core/`, `backend/src/app/main.py`, `backend/src/app/modules/registry.py` and `backend/src/app/openapi.py`.

## Acceptance points

- [ ] PLAT-1: Each request writes one JSON line with exactly `time`, `level`, `event` (`request`), `method`, `path`, `status` and `duration_ms`.
- [ ] PLAT-2: The logged path is the route template, or `unmatched`; a path value and the query are never logged.
- [ ] PLAT-3: A request that ends in an unhandled error is logged with status 500.
- [ ] PLAT-4: The settings default to `APP_ENV=dev`, `LOG_LEVEL=INFO`, the database `data/app.db` under the top folder, no release, `COOKIE_SECURE=true` and two empty tokens. An empty `LOG_LEVEL` or `COOKIE_SECURE` means the default.
- [ ] PLAT-5: A bad `LOG_LEVEL` or `COOKIE_SECURE` stops the start with the setting's name, and `COOKIE_SECURE=false` stops it when `APP_ENV` is `production`.
- [ ] PLAT-6: Only `core/settings.py` reads the environment.
- [ ] PLAT-7: A relative `DATABASE_PATH` is read from the top folder of the repository, not from the folder the app started in.
- [ ] PLAT-8: A copy of `.env.example` starts the backend, and its `LOG_LEVEL` is the default.
- [ ] PLAT-9: A database connection makes the folder of the file, turns on foreign keys and waits up to 5 seconds for a lock. The connection of the checks opens only a file that exists and never makes one.
- [ ] PLAT-10: Importing the app and making the API description make no database file; the app is built on first use (`uvicorn app.main:app`) and then kept.
- [ ] PLAT-11: The start applies the migrations. A changed migration that was applied stops the start with its file name.
- [ ] PLAT-12: Migrations apply in order, each once, all in one transaction. A failed one leaves nothing of its run, and the ones applied before stay.
- [ ] PLAT-13: Two processes that start at the same time apply each migration once.
- [ ] PLAT-14: An older release starts on a database that a newer release migrated.
- [ ] PLAT-15: The applied migrations are kept with their hash and their time.
- [ ] PLAT-16: A migration file is named `NNNN_<lowercase name>.sql`, with a number no other file has. A file that holds a transaction statement, or is not UTF-8, stops the load with its name.
- [ ] PLAT-17: Every migration is expand only, unless its first line is `-- contract: <reason>`.
- [ ] PLAT-18: The migrations code imports nothing of the app, so the deployer can load it alone.
- [ ] PLAT-19: Every cookie is HttpOnly, SameSite=Lax and Path=/; `Secure` follows `COOKIE_SECURE`. Only `core/cookies.py` sets or clears a cookie.
- [ ] PLAT-20: The app serves every router of the registry. The registry has one import line and one list line per module, and a line for a module that is gone stops the app with the module's name.
- [ ] PLAT-21: Nothing outside a module imports it, a module imports no other module, and services and models import no route and no FastAPI.
- [ ] PLAT-22: The API description `backend/openapi.json` is the same every time, is up to date, and names `/health`; `python -m app.openapi` prints it.
