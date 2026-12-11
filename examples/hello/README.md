# hello

The example module. It shows the shape of a module in both halves of the starter.

## What it shows

- Backend: the route `GET /hello` with an optional `name` (at most 80 characters). It answers `{"message": "Hello, <name>!"}`, or `Hello, world!` with no name.
- Frontend: the page `/hello`. It asks the backend for the greeting with no name and shows it in the four states of the home page: loading, ok, empty, and an error after 5 seconds at the latest.

## The files

All of them are listed in `manifest.yaml`. Its spec is `docs/specs/hello.md`: the acceptance points, each tied to a test.

- `backend/src/app/modules/hello/`: `routes.py`, `service.py`, `models.py`.
- `backend/tests/modules/hello/`: the route tests and the property tests of the service.
- `frontend/app/(hello)/hello/page.tsx`: the page. The folder `(hello)` is a route group, so it is not part of the address.
- `frontend/components/hello/`: `Greeting.tsx` (what is shown) and `fetchGreeting.ts` (the call).
- `frontend/tests/modules/hello/` and `frontend/tests/e2e/hello.spec.ts`: the unit tests and the browser test.
- Two lines in `backend/src/app/modules/registry.py`, quoted in the manifest.

The files `backend/openapi.json`, `frontend/lib/api/schema.d.ts` and `CHANGELOG.md` also mention the route.

## Remove it by hand

`make new-project` does this and more (see "Start a real project" in `docs/guides/code-skeleton.md`). To remove only this module and keep the rest as it is:

1. Delete the six paths of the manifest: `backend/src/app/modules/hello`, `backend/tests/modules/hello`, `frontend/app/(hello)`, `frontend/components/hello`, `frontend/tests/modules/hello` and `frontend/tests/e2e/hello.spec.ts`.
2. Delete the two registry lines in `backend/src/app/modules/registry.py`: `from app.modules.hello import routes as hello` and `hello.router,`.
3. Delete the folder `examples/hello` (this file and the manifest), and the module's spec `docs/specs/hello.md`. While the manifest is there, it lists paths that are gone, and a factory test fails.
4. Run `make api-client`. It makes `backend/openapi.json` and `frontend/lib/api/schema.d.ts` again, without the route.
5. Where `CHANGELOG_RECORD=on` in `.factory/config.env`: add a changelog entry file, for example `changelog.d/<issue>-remove-hello.md` holding `- The example module was removed.` The deleted files are product files, so the changelog rule asks for a new entry (a new line under `Unreleased` in `CHANGELOG.md` still counts). The older line about the module may stay.
6. Run `make check`. Then commit everything together, with a `Step:` line where `STEP_RECORD=on`.

The manifest lists no dependency group, package or setting: the module added none.
