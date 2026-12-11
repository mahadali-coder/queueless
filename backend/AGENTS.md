# Rules for the backend

These rules add to the `AGENTS.md` at the top of the repository.

- Logic goes in `src/app/services/`. A route in `src/app/api/` reads the request, calls a service and gives back a model from `src/app/models/`. See rules 5 and 6 of `docs/guides/architecture-rules.md`.
- A feature with its own routes is a module: one folder `src/app/modules/<name>/` (`routes.py`, `service.py`, `models.py`) and two lines in `src/app/modules/registry.py` (the import and the entry in the list). A single route of the app's core, like `/health`, goes in `src/app/api/` instead ("Add a route"). See rule 9 and "A module" in `docs/guides/code-skeleton.md`.
- Write the test before the code. Tests are in `tests/`; a property test uses Hypothesis. Type checking is strict: add no ignore comment.
- Only `src/app/core/settings.py` reads the environment. Log with `app.core.logging`; never log a query string, a name or personal data.
- After a change of a response shape or a route, run `make api-client` and commit `openapi.json` and the frontend types with it.
- Where `CHANGELOG_RECORD=on` in `.factory/config.env`: for a change to the product, add an entry file `changelog.d/<issue>-<short-name>.md` for `CHANGELOG.md`, with one line that starts with `- `.
- `make test` runs these tests; `make check` runs the whole gate.
