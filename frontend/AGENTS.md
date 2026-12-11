# Rules for the frontend

These rules add to the `AGENTS.md` at the top of the repository.

- A page in `app/` holds little: it calls `lib/` and shows `components/`. A component gets what it shows as props and does not fetch. `lib/` has the logic and the calls, and no React.
- Write the test before the code. Tests are in `tests/` (Vitest). Type checking is strict: use no ignore comment and no `any`.
- A page asks `/api/...`; `next.config.ts` sends that to `API_URL`. Never write the backend's address in a component.
- Only `lib/settings.ts` reads the environment. Never edit `lib/api/schema.d.ts` by hand: run `make api-client` after a backend change.
- Where `CHANGELOG_RECORD=on` in `.factory/config.env`: for a change to the product, add an entry file `changelog.d/<issue>-<short-name>.md` for `CHANGELOG.md`, with one line that starts with `- `.
- `make dev` runs the app (it switches off Next.js usage data); `make test` runs these tests; `make check` runs the whole gate.
