# frontend

The frontend (TypeScript, Next.js). It shows if the backend is up.

- `make dev` starts it with the backend. The page is at http://localhost:3000. It listens on this machine only.
- `make test` runs its tests (Vitest). `make check` runs all the checks of the gate.
- `API_URL` says where the backend is. The default is `http://127.0.0.1:8000`.
- The rules for this part are in `AGENTS.md`.
- The version of the product is only in `CHANGELOG.md` at the top of the repository. `package.json` holds `0.0.0` on purpose, and nobody keeps it in step. JSON takes no comment, so the note is here.
- `tsconfig.check.json` is the settings file of the gate's type check. The gate has its own because `tsconfig.json` also reads the files a build left in `.next/`, and those fail the check after a page is deleted. Next.js keeps its own lines in `tsconfig.json`.
- A module with a page has a route group `app/(<name>)/`, `components/<name>/` and `tests/modules/<name>/`. Only those folders may import its parts; ESLint says so. See "A module" in `docs/guides/code-skeleton.md`.
- `lib/api/schema.d.ts` is made by `make api-client`; do not edit it by hand. See `docs/guides/code-skeleton.md`.

## The browser test

`tests/e2e/` holds a browser test (Playwright, Chromium, no screen). Only the full check (`make check`) runs it. It starts its own backend and its own frontend on ports that the gate chooses (8010 and 3010 when they are free, otherwise other free ones; `API_PORT` and `WEB_PORT` fix them), so `make dev` and a second gate can keep running. See `docs/guides/the-gate.md`.

- `./install.sh` and `make setup` download Chromium. On Linux, Chromium also needs system packages. `./install.sh` asks once and runs Playwright's own command with sudo (as root, in CI, it asks nothing). It is a long list that changes with each Playwright version, so it is not in the tool list.
- If you said no, or you use `make setup`: `make doctor` says "cannot start" and tells you to run `./install.sh`. The installer shows the full command and asks before it runs it. The command gets its own search path: the folders of pnpm and node, then the system folders. So this guide does not give a line to type by hand. Playwright lists no system packages for macOS. This was not tried on macOS.
- CI installs the system packages before the gate runs, with `playwright install-deps chromium` in the folder of the gate (the Playwright of the main branch, not the one of the change). The gate then downloads the Chromium of the change. A change that moves to a Playwright version with new system packages fails in CI until that version is on main.
- Run it by hand: `pnpm --dir frontend exec playwright test`.
