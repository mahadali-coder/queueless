# backend

The backend (Python 3.13, FastAPI). The rules for working in it are in `AGENTS.md`.

- `make dev` starts it (port 8000) with the frontend. `make test` runs its tests. `make check` runs all the checks of the gate.
- `src/app/api/` holds the routes, `services/` the logic, `models/` the shapes, `core/` the settings, the log, the database and its migrations, the cookies and the telemetry.
- `src/app/modules/` holds the features, one folder each. `modules/registry.py` lists them. The starter ships one example module, described in `examples/`; a new project keeps it as a reference until `make remove-example`.
- Settings come from the environment (`.env` at the top). `LOG_LEVEL` and `APP_ENV` are two of them, both optional. A bad `LOG_LEVEL` stops the start and names the setting. `APP_ENV` takes any value. Every setting is in [code-skeleton.md, "Settings"](../docs/guides/code-skeleton.md#settings).
- `openapi.json` is the description of the API. `make api-client` makes it; do not edit it by hand.
- The version of the product is in `CHANGELOG.md` at the top of the repository. `pyproject.toml` holds `0.0.0` and is not kept in step.
- `make mutation` changes the services (and the `service.py` of each module) in small ways and runs the tests. It is advice only.

See `docs/guides/code-skeleton.md`.
