# QueueLess Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Students of Özyeğin University see how busy 20 campus places are, report with one tap, and find the least busy place.

**Architecture:** One new module `queues` copied from the shape of `hello`: a SQLite migration with seeded locations, a service that computes status from the last 30 minutes of reports, three routes, and one Next.js page `/queues` made of props-only components plus small call functions. No accounts, no new dependencies.

**Tech Stack:** FastAPI, SQLite (stdlib), pytest + Hypothesis, Next.js 16, React 19, `openapi-fetch`, Vitest, Playwright.

**Spec:** `docs/specs/queues.md` (approved; the ids `QUEUE-1` to `QUEUE-21` are the points each test names with `# spec: <ID>`).

## Global Constraints

- Window: reports from the last **30 minutes** count; `level` is their average rounded **half up** (2.5 gives 3); levels are whole numbers **1 to 4**.
- Categories, exactly: `dining`, `markets`, `study`, `sports`, `services`, `shuttle`. Kinds: `queue` (dining, markets, services, shuttle) and `crowd` (study, sports).
- Words: `queue` kind: `No line`, `Short`, `Long`, `Very long`. `crowd` kind: `Plenty of space`, `Some space`, `Busy`, `Full`. No level: `No recent reports`.
- Page copy, exact: heading `QueueLess`; `Loading locations…`; banner `Least busy now`; `No recent reports yet. Be the first to report.`; link `More info`; alerts `The backend cannot be reached.` and `Could not send your report. Try again.`; filter buttons `All`, `Dining`, `Markets`, `Study`, `Sports`, `Services`, `Shuttle`.
- Time limits: a call gives up after **5 seconds**; the page asks again every **30 seconds** and after each report.
- Phone (manual): 375 px wide, one column, report buttons at least **44 px** high.
- Repo rules (`AGENTS.md`): test before code, each test names its points with `# spec: <ID>` (backend) or `// spec: <ID>` (frontend); strict types, no `any`, no ignore comments; a component gets props and never fetches; only `lib/settings.ts` and `core/settings.py` read the environment; migrations only add (`CREATE TABLE`, `CREATE INDEX`, `INSERT INTO`) and name their columns in every `INSERT`; never push; commit only when the person has agreed to commits for this build.
- **Do not add `examples/queues/manifest.yaml`.** `make remove-example` deletes every manifest's files; this module is the product.
- Do not edit shared files: `frontend/app/page.tsx` (the home page, `WEB-1` to `WEB-3`), `globals.css`, `registry.py` apart from its two lines, or any control file. Styles go in `frontend/components/queues/queues.module.css`.
- Run backend tests with `uv run --frozen --project backend pytest <path> -q` and frontend tests with `cd frontend && ./node_modules/.bin/vitest run <path>` (both checked on this machine). `make check-changed` between tasks; `make check` once, at the end.

## Review Focus

Inputs the spec implies but its points do not pin; each is tested in the task that owns it.

1. **Double tap.** Two quick taps on one button must send one report. (Task 4, `page.test.tsx`.)
2. **Late answers.** A slow answer for the old category or an old poll must not overwrite newer data. (Task 4.)
3. **Wrong body types.** `{"level": "3"}`, `3.0`, `true`, `null`, `{}`, and a body that is not JSON all give 422 and store nothing. (Task 2.)
4. **Odd location ids.** `/queues/locations/abc/reports` gives 422, and `0`, `-1` and `99999999999` give 404; nothing is stored. (Task 2.)
5. **Odd display values.** `1 report, just now` (singular, under a minute, even a time slightly in the future) and a level from the backend outside 1 to 4 must not crash or show the wrong words. (Task 3.)

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/src/app/migrations/0004_queues.sql` | Tables `locations`, `reports`, the index, the 20 seed rows |
| `backend/src/app/modules/queues/{__init__,models,service,routes}.py` | Shapes, logic, the three routes |
| `backend/src/app/modules/registry.py` | Two lines that switch the module on |
| `backend/tests/modules/queues/{conftest,test_queues_service,test_queues_routes}.py` | Backend tests |
| `backend/openapi.json`, `frontend/lib/api/schema.d.ts` | Made by `make api-client` |
| `frontend/components/queues/` | `types.ts`, `words.ts`, `callApi.ts`, `fetchLocations.ts`, `fetchLeastBusy.ts`, `submitReport.ts`, `LocationCard.tsx`, `LeastBusyBanner.tsx`, `CategoryFilter.tsx`, `queues.module.css` |
| `frontend/app/(queues)/queues/page.tsx` | State, polling, wiring |
| `frontend/tests/modules/queues/`, `frontend/tests/e2e/queues.spec.ts` | Frontend tests |

---

### Task 1: Data layer: migration, models, service (about 25 min)

**Files:**
- Create: `backend/src/app/migrations/0004_queues.sql`, `backend/src/app/modules/queues/__init__.py` (empty), `models.py`, `service.py`
- Create: `backend/tests/modules/queues/conftest.py`, `backend/tests/modules/queues/test_queues_service.py`

**Interfaces:**
- Produces, in `models.py`: `Category = Literal["dining","markets","study","sports","services","shuttle"]`, `Kind = Literal["queue","crowd"]`; `class LocationStatus(BaseModel)` with `id: int, name: str, category: Category, kind: Kind, building: str | None, note: str | None, info_url: str | None, level: int | None, report_count: int, last_report_at: str | None`; `class ReportIn(BaseModel)` with `model_config = ConfigDict(extra="forbid")` and `level: Annotated[int, Field(strict=True, ge=1, le=4)]`; `class LeastBusy(BaseModel)` with `location: LocationStatus | None`.
- Produces, in `service.py`: `WINDOW = timedelta(minutes=30)`; `half_up(total: int, count: int) -> int`; `list_locations(conn: sqlite3.Connection, now: datetime, category: Category | None = None) -> list[LocationStatus]`; `add_report(conn, location_id: int, level: int, now: datetime) -> LocationStatus | None` (None when the location does not exist); `least_busy(conn, now, category: Category | None = None) -> LocationStatus | None`.
- Produces, in `conftest.py`: fixture `db(client: TestClient) -> Iterator[sqlite3.Connection]` (the `client` fixture already migrated this test's database; open it with `app.core.db.connect()`, close after).

- [ ] **Step 1: Write the failing tests** in `test_queues_service.py`, with a fixed `NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)`:
  - `# spec: QUEUE-1` `test_the_seed_holds_the_20_locations_in_order`: the names from the spec's table in order (markers like "(unconfirmed)" removed, so `Main dining hall`, `Student Center café`, `Bookstore (Kitabevi)`; shuttle buildings are `Campus shuttle stop`); categories and kinds as in the table; the dining hall's note is `Usually very busy Mon–Fri 12:00–13:00 (long lines)`; the library's `info_url` is `https://library.ozyegin.edu.tr/en/opening-hours`; the five shuttles end in `route_id=27`, `6`, `4`, `13`, `8` of `https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id=`.
  - `# spec: QUEUE-3` `half_up` property (Hypothesis): for lists of 1 to 50 levels, `half_up(sum, len)` equals `floor(sum/len + 0.5)`; plus `test_two_and_a_half_rounds_up`: `half_up(5, 2) == 3`.
  - `# spec: QUEUE-3`: reports at 29 minutes count, at 31 minutes do not; with none recent `level is None`, `report_count == 0`, `last_report_at is None`; `last_report_at` is the newest report's time.
  - `# spec: QUEUE-5` `add_report` returns the updated status and `None` for id `0`, `-1`, `99999999999`.
  - `# spec: QUEUE-8`: `PRAGMA table_info(reports)` names exactly `id, location_id, level, created_at`.
  - `# spec: QUEUE-9`: two locations with averages 2.0 and 2.4 give the 2.0 one (compared unrounded: 2.4 and 2.5 both round differently but rank by the raw value); a tie goes to more recent reports, then lower id.
  - `# spec: QUEUE-10`: no recent reports anywhere gives `None`; a location with only a 40-minute-old report is never returned; `category="sports"` ignores a better dining location.
- [ ] **Step 2: Run to verify it fails:** `uv run --frozen --project backend pytest backend/tests/modules/queues -q`. Expected: FAIL (module not found).
- [ ] **Step 3: Write `0004_queues.sql`:** `CREATE TABLE locations (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, category TEXT NOT NULL, kind TEXT NOT NULL, building TEXT, note TEXT, info_url TEXT)`; `CREATE TABLE reports (id INTEGER PRIMARY KEY, location_id INTEGER NOT NULL REFERENCES locations(id), level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 4), created_at TEXT NOT NULL)`; `CREATE INDEX reports_by_location ON reports (location_id, created_at)`; then 20 `INSERT INTO locations (name, category, kind, building, note, info_url) VALUES (...)` in the spec's order (ids 1 to 20 follow). No `ON CONFLICT`, no `UPDATE`.
- [ ] **Step 4: Write `models.py` and `service.py`** as in Interfaces. Approach: one SQL query per call that joins `locations` to the reports with `created_at >= ?` (the window start, formatted with `app.services.errors.stamp`) and groups by location, giving `COUNT`, `SUM(level)`, `MAX(created_at)`; compute `level` with integer `half_up(total, count)`, never a float; `least_busy` ranks by `total / count` as a fraction (compare `total * other_count` against `other_total * count`, or sort with `fractions.Fraction`), then by `-count`, then `id`. Store `created_at` with `stamp(now)`.
- [ ] **Step 5: Run the tests:** same command. Expected: PASS. Then `uv run --frozen --project backend pytest backend/tests -q -k "migration or boundar"`. Expected: PASS (the expand-only and module-boundary tests accept the new file).
- [ ] **Step 6: Commit**
  ```bash
  git add backend/src/app/migrations/0004_queues.sql backend/src/app/modules/queues backend/tests/modules/queues
  git commit -m "Add the queues data layer: locations, reports, status

  Co-Authored-By: Claude Code <noreply@anthropic.com>"
  ```

### Task 2: Routes, registry, API description (about 20 min)

**Files:**
- Create: `backend/src/app/modules/queues/routes.py`, `backend/tests/modules/queues/test_queues_routes.py`
- Modify: `backend/src/app/modules/registry.py` (the import `from app.modules.queues import routes as queues` and the entry `        queues.router,`)
- Generated: `backend/openapi.json`, `frontend/lib/api/schema.d.ts`

**Interfaces:**
- Consumes: Task 1's `list_locations`, `add_report`, `least_busy`, models.
- Produces: `GET /queues/locations?category=` → `list[LocationStatus]`; `POST /queues/locations/{id}/reports` (body `ReportIn`) → 201 `LocationStatus`; `GET /queues/least-busy?category=` → `LeastBusy`. `category` is typed `Category | None`, so FastAPI gives 422 for an unknown one. `{id}` is `int`. A dependency `database(request: Request) -> Iterator[sqlite3.Connection]` opens `connect(request.app.state.settings)` and closes it. `now` is `datetime.now(UTC)`.

- [ ] **Step 1: Write the failing tests** in `test_queues_routes.py` (use the `client` and `db` fixtures; insert old reports with `service.add_report(db, id, level, now=datetime.now(UTC) - timedelta(minutes=45))`):
  - `# spec: QUEUE-2`: the list has 20 items in seed order; each has exactly the keys `id, name, category, kind, building, note, info_url, level, report_count, last_report_at`.
  - `# spec: QUEUE-4`: `?category=dining` returns 5 items; `?category=food` and `?category=Dining` return 422.
  - `# spec: QUEUE-5`: POST `{"level": 3}` to location 1 returns 201, `level == 3`, `report_count == 1`; a following GET shows the same.
  - `# spec: QUEUE-6` (parametrised): bodies `{"level": 0}`, `{"level": 5}`, `{"level": "3"}`, `{"level": 3.0}`, `{"level": true}`, `{"level": null}`, `{}`, `{"level": 2, "name": "Ada"}`, and the text `not json` all return 422, and `SELECT COUNT(*) FROM reports` is 0.
  - `# spec: QUEUE-7` (parametrised): ids `0`, `-1`, `99999999999` return 404 and `abc` returns 422; nothing is stored.
  - `# spec: QUEUE-9, QUEUE-10`: `GET /queues/least-busy` is `{"location": null}` on an empty database; after reports it returns the lowest-average location; `?category=sports` limits it; `?category=food` returns 422.
  - `# spec: QUEUE-11`: `json.loads(render())["paths"]` contains the three paths (`from app.openapi import render`).
- [ ] **Step 2: Run to verify it fails:** `uv run --frozen --project backend pytest backend/tests/modules/queues/test_queues_routes.py -q`. Expected: FAIL (404 on the routes).
- [ ] **Step 3: Write `routes.py`** as in Interfaces (`router = APIRouter(prefix="/queues")`; declare `/least-busy` before nothing that could shadow it; the POST sets `status_code=201`, raises `HTTPException(404)` when the service gives `None`). Add the two registry lines.
- [ ] **Step 4: Run the tests.** Expected: all but `test_the_committed_description_is_up_to_date` in `backend/tests/test_openapi.py` pass; that one is stale until Step 5.
- [ ] **Step 5: Run `make api-client`**, then `uv run --frozen --project backend pytest backend/tests -q`. Expected: all pass, and `git diff --stat` shows `openapi.json` and `schema.d.ts` changed.
- [ ] **Step 6: Commit** the module, the registry, the tests and the two generated files together: `git commit -m "Add the queues routes and API description"` (with the Co-Authored-By line).

### Task 3: Frontend words, calls, components (about 30 min)

**Files:**
- Create in `frontend/components/queues/`: `types.ts`, `words.ts`, `callApi.ts`, `fetchLocations.ts`, `fetchLeastBusy.ts`, `submitReport.ts`, `LocationCard.tsx`, `LeastBusyBanner.tsx`, `CategoryFilter.tsx`, `queues.module.css`
- Create in `frontend/tests/modules/queues/`: `words.test.ts`, `calls.test.ts`, `LocationCard.test.tsx`, `LeastBusyBanner.test.tsx`, `CategoryFilter.test.tsx`

**Interfaces:**
- Consumes: the generated `components["schemas"]` of `lib/api/schema.d.ts`; `Fetch` from `lib/health`; `apiClient` from `lib/api/client`.
- Produces in `types.ts`: `LocationStatus = components["schemas"]["LocationStatus"]`; `CategoryChoice = "all" | Category`; `CATEGORY_BUTTONS: readonly { value: CategoryChoice; label: string }[]` in the order `All, Dining, Markets, Study, Sports, Services, Shuttle`.
- Produces in `words.ts`: `levelWords(kind: "queue" | "crowd"): readonly [string, string, string, string]`; `statusWords(kind, level: number | null): string` (anything that is not 1 to 4 gives `No recent reports`); `reportSummary(count: number, lastAt: string | null, now: Date): string` (`""` for 0; `1 report, just now`; `3 reports, 4 min ago`; under a minute or a time in the future gives `just now`).
- Produces in `callApi.ts`: `callApi(get: Fetch, timeoutMs: number, run: (api: ReturnType<typeof apiClient>, signal: AbortSignal) => Promise<R>): Promise<R | "error">`, which builds `apiClient({ fetch })` where `fetch` hands `get` the path **with its query string** (`pathname + search`; the `hello` version drops the query) and `{ signal, method, headers, body }` from the request, and returns `"error"` on a throw or a timeout.
- Produces: `fetchLocations(category: CategoryChoice, get?: Fetch, timeoutMs?: number): Promise<{ kind: "ok"; locations: LocationStatus[] } | { kind: "error" }>`; `fetchLeastBusy(category, get?, timeoutMs?): Promise<{ kind: "ok"; location: LocationStatus | null } | { kind: "error" }>`; `submitReport(id: number, level: number, get?, timeoutMs?): Promise<{ kind: "ok"; location: LocationStatus } | { kind: "error" }>`. Defaults `get = (url, init) => fetch(url, init)`, `timeoutMs = 5000`. `all` sends no `category`.
- Produces components: `LocationCard({ location, now, busy, onReport }: { location: LocationStatus; now: Date; busy: boolean; onReport: (level: number) => void })`; `LeastBusyBanner({ category, view }: { category: CategoryChoice; view: { kind: "loading" } | { kind: "ok"; location: LocationStatus | null } | { kind: "error" } })`; `CategoryFilter({ selected, onSelect }: { selected: CategoryChoice; onSelect: (c: CategoryChoice) => void })`.

- [ ] **Step 1: Write the failing tests** (Vitest, in the style of `tests/modules/hello`):
  - `words.test.ts`, `// spec: QUEUE-13`: `levelWords("queue")` equals `["No line","Short","Long","Very long"]`, `levelWords("crowd")` equals `["Plenty of space","Some space","Busy","Full"]`; `statusWords("queue", null|0|5|2.5)` is `No recent reports`; `reportSummary(1, <30 s ago>, now)` is `1 report, just now`, `(3, <4 min ago>, now)` is `3 reports, 4 min ago`, `(0, null, now)` is `""`, a time 5 s in the future is `just now`.
  - `calls.test.ts`: `// spec: QUEUE-16, QUEUE-17` `fetchLocations("dining")` asks `/api/queues/locations?category=dining` and `"all"` asks `/api/queues/locations`; `fetchLeastBusy("sports")` asks `/api/queues/least-busy?category=sports`; `// spec: QUEUE-14` `submitReport(7, 3)` sends `POST /api/queues/locations/7/reports` with JSON body `{"level":3}`; `// spec: QUEUE-18` for each call, a 500, a refused call and no answer within 20 ms (pass `timeoutMs = 20`) give `{ kind: "error" }`.
  - `LocationCard.test.tsx`: `// spec: QUEUE-12` shows name, building and note; `// spec: QUEUE-13` shows `Long` for a queue-kind level 3 and `Busy` for crowd-kind level 3, `No recent reports` for `null`, and `3 reports, 4 min ago`; `// spec: QUEUE-14` four buttons named with the kind's words, clicking `Short` calls `onReport(2)`, and with `busy` all four are disabled; `// spec: QUEUE-19` an `info_url` shows a `More info` link with `target="_blank"` and `rel="noopener noreferrer"`, none without it.
  - `LeastBusyBanner.test.tsx`, `// spec: QUEUE-15`: shows `Least busy now`, the name and status; with `location: null` shows `No recent reports yet. Be the first to report.`.
  - `CategoryFilter.test.tsx`, `// spec: QUEUE-16`: seven buttons in order, the selected one has `aria-pressed="true"`, clicking `Dining` calls `onSelect("dining")`.
- [ ] **Step 2: Run to verify it fails:** `cd frontend && ./node_modules/.bin/vitest run tests/modules/queues`. Expected: FAIL (files not found).
- [ ] **Step 3: Implement** the files as in Interfaces. Components import only from their own folder and `lib/`. `queues.module.css`: cards in one column, `min-height: 44px` on report buttons, no horizontal overflow, readable at 375 px.
- [ ] **Step 4: Run the tests** (same command) and `cd frontend && ./node_modules/.bin/tsc --noEmit -p tsconfig.check.json && ./node_modules/.bin/eslint components tests`. Expected: PASS, no type or lint errors.
- [ ] **Step 5: Commit:** `git commit -m "Add the queues components and API calls"` (with the Co-Authored-By line).

### Task 4: The page: state, polling, errors (about 25 min)

**Files:**
- Create: `frontend/app/(queues)/queues/page.tsx`, `frontend/tests/modules/queues/page.test.tsx`

**Interfaces:**
- Consumes: everything Task 3 produces. Default export `QueuesPage()` (client component, `"use client"`).
- Behaviour decisions: state is `category`, `locations` (last good list, kept when a later call fails), `banner`, `pendingId: number | null`, `failed: boolean`. A request counter (a `useRef`) ignores any answer that is not from the latest `refresh()`. `refresh()` fetches the list and the banner for the current category. A `setInterval` of 30 000 ms calls it and is cleared on unmount, and an answer after unmount sets nothing. A tap sets `pendingId`, calls `submitReport`, then on `ok` replaces that card from the answer and calls `refresh()`; on error shows `Could not send your report. Try again.` as `role="alert"` and leaves the card; `pendingId` clears in both cases. A second tap while `pendingId !== null` does nothing. `now` for the cards is `new Date()` at render. The list failing shows `The backend cannot be reached.` as `role="alert"`. A `<main>` holds `<h1>QueueLess</h1>`, the filter, the banner and the cards.

- [ ] **Step 1: Write the failing tests** (stub `fetch` with `vi.stubGlobal`, as `tests/modules/hello/page.test.tsx` does; `vi.useFakeTimers` where time matters):
  - `// spec: QUEUE-12` heading `QueueLess` and `Loading locations…` first, then a card per location the stub returns.
  - `// spec: QUEUE-14` tapping a button posts once, the card shows the new status without reload, the card's buttons are disabled while the answer is pending.
  - **Review Focus 1** `// spec: QUEUE-14` two clicks on the same button before the answer arrives send exactly one POST.
  - `// spec: QUEUE-16` choosing `Dining` asks `/api/queues/locations?category=dining` and `/api/queues/least-busy?category=dining`, and shows only what came back.
  - **Review Focus 2** `// spec: QUEUE-16, QUEUE-17` a slow answer for `All` that arrives after the answer for `Dining` does not replace the Dining cards.
  - `// spec: QUEUE-17` after 30 000 ms the page asks again; after a report it asks again.
  - `// spec: QUEUE-17` unmounting before the answer comes shows nothing and does not fail, and no timer is left.
  - `// spec: QUEUE-18` a refused list call shows `The backend cannot be reached.` as an alert and keeps the last good cards after a later failure; a failed POST shows `Could not send your report. Try again.` and the card keeps its status.
- [ ] **Step 2: Run to verify it fails:** `cd frontend && ./node_modules/.bin/vitest run tests/modules/queues/page.test.tsx`. Expected: FAIL (page not found).
- [ ] **Step 3: Implement `page.tsx`** as in Interfaces.
- [ ] **Step 4: Run all frontend tests, types and lint:** `cd frontend && ./node_modules/.bin/vitest run && ./node_modules/.bin/tsc --noEmit -p tsconfig.check.json && ./node_modules/.bin/eslint .`. Expected: PASS, nothing else broken (the module-import lint rule accepts the new route group).
- [ ] **Step 5: Run it for real:** `make dev`, open `http://localhost:3000/queues`; see 20 cards, tap a report, see the status change and the banner name that place; stop it with Ctrl-C. Expected: works with no console error.
- [ ] **Step 6: Commit:** `git commit -m "Add the queues page"` (with the Co-Authored-By line).

### Task 5: Browser test, README, the gate (about 20 min; cut the browser test first if time is short)

**Files:**
- Create: `frontend/tests/e2e/queues.spec.ts`
- Modify: `README.md` (a short "Run it" and "What it does" section)

- [ ] **Step 1: Write `queues.spec.ts`** in the style of `hello.spec.ts`: `// spec: QUEUE-12` `/queues` shows the heading and 20 cards; `// spec: QUEUE-14` tapping a button on the first card changes its words from `No recent reports`; `// spec: QUEUE-18` aborting `**/api/queues/locations**` shows the alert `The backend cannot be reached.`.
- [ ] **Step 2: Write the README section** (what QueueLess is, `make dev`, the address `/queues`, the three routes). No secrets, no personal data.
- [ ] **Step 3: Run the gate:** `make check`. Expected: every step passes (it takes 10 to 15 minutes; start it in the background and read the result). If the spec rules fail, the message names the point with no test or a test naming an unknown id: fix the id or add the test.
- [ ] **Step 4: Manual points.** `QUEUE-20`: open the page at 375 px in the browser tools and check one column, 44 px buttons, no sideways scroll. `QUEUE-21`: the person checks the places the spec marks (unconfirmed) on campus and tells the agent the corrections; if the app has already run on the demo machine, a correction is a new `0005_*.sql` whose first line is `-- contract: <reason>`; otherwise edit `0004` and delete the local `data/app.db`.
- [ ] **Step 5: Commit:** `git commit -m "Add the queues browser test and README"` (with the Co-Authored-By line). Do not push.

---

## Self-review

- **Spec coverage:** QUEUE-1 (T1), 2 (T2), 3 (T1), 4 (T2), 5 (T1, T2), 6 (T2), 7 (T2), 8 (T1), 9 (T1, T2), 10 (T1, T2), 11 (T2), 12 (T3, T4), 13 (T3), 14 (T3, T4), 15 (T3), 16 (T3, T4), 17 (T3, T4), 18 (T3, T4), 19 (T3), 20 and 21 (T5, manual). No gaps.
- **Names agree across tasks:** `LocationStatus`, `ReportIn`, `LeastBusy`, `half_up`, `list_locations`, `add_report`, `least_busy`, `callApi`, `fetchLocations`, `fetchLeastBusy`, `submitReport`, `CategoryChoice`.
- **Known risk:** the query string. `hello`'s call wrapper hands the path only; `callApi` must hand `pathname + search`, and `calls.test.ts` pins it.
