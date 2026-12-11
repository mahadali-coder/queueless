# Readiness score

`make readiness` reads a repository and prints a score out of 100, with a reason for every lost point. It is advice. It changes nothing in the repository it reads and it is part of no check: `make check`, the git hooks and CI never run it.

    make readiness                      # this repository; its tests run
    make readiness REPO=../other        # another repository; its tests do not run
    make readiness REPO=../other RUN_TESTS=1

`REPO` and `RUN_TESTS` must be given on the command line. The same names in your shell environment do not count. Without `make`: `uv run --project factory python factory/scripts/readiness.py --repo <folder> [--run-tests]`.

The output is plain text, one line per check: `pass`, or `fail` or `unknown` with the reason. The same input gives the same text. A folder that is not a git work tree stops with one line and exit code 2.

## What the score means

The 21 checks sit in five areas. Each area is worth 20 points. The points of an area are shared by its checks that are not `unknown`: one `fail` among three checks costs 6.7 points. A check that is `unknown` costs nothing and also adds nothing. If every check of an area is `unknown`, that area is left out of the total.

So the last line reads `Readiness: 72 out of 80`: the second number is 20 for every area that could be read. A score out of 80 and a score out of 100 are not the same measure. Look at the `unknown` lines before you compare two scores. If nothing at all could be read, the line is `Readiness: unknown (nothing could be read)`. Points are rounded to a whole number at the end; the area lines are rounded on their own, so they may not add up to the total by one.

## Tests, and why they run only sometimes

Two checks need the tests to run: "Tests pass" and "Unit tests within the limit". Running tests of a repository runs its code. So:

- For this repository (`make readiness` with no `REPO`: the starter, or a project the installer set up), the tests run once, for both checks.
- For another repository they do not run, unless you ask with `RUN_TESTS=1` (or `--run-tests`). Without it, both checks are `unknown`: "not run: pass --run-tests to run the tests of this repository (that runs its code)". Ask only for a repository you trust.
- The test command is known in two cases. A repository with `factory/scripts/product_check.py` and a `Makefile` with a `test:` target (the starter, or a project made from it) runs `make test`. A project that `factory/install` set up has neither, so when `PRODUCT_PARTS` in its `.factory/config.env` is empty, `TEST_CMD` there is the test command: it is read and run the way the gate's test step runs it (by `/bin/sh`, in the top folder). If that `TEST_CMD` is empty, both checks are `unknown`: "TEST_CMD in .factory/config.env is empty". In any other case (no settings file, or `PRODUCT_PARTS` names a part but there is no `make test`), both checks are `unknown`: "no known test command".
- A run that timed out (30 minutes) or could not start (exit code 124, 126 or 127) is `unknown`, not `fail`, for both checks. Any other non-zero code is a real failure of the tests: "Tests pass" is `fail`.
- A run whose tests failed is not timed: "Unit tests within the limit" is then `unknown`, with the exit code. A failed run may have stopped early, so its time is not the time of the tests.
- The run can leave what the tests leave (coverage reports, caches). Nothing else is written.

The time of a run is not printed. A `fail` for the limit gives it rounded up to a whole ten seconds.

## The limit

`UNIT_TEST_LIMIT_SECONDS` in `.factory/config.env` is 20. It was measured on one machine (Linux, 2026-10-11): `time make test` three times took 7.5, 7.8 and 7.5 seconds. The limit is twice the slowest, rounded up to a whole ten. On a slower machine the check can fail with nothing wrong; change the number there. If it is missing or not a number, the check is `unknown`.

## The checks

The table says when a check passes and when it is `unknown`. Where a check is neither, it fails with a reason. Every check is also `unknown` when the check itself breaks: "the check itself failed: <error type>"; the other checks still run.

### Setup works

| Check | Passes when | Unknown when |
|---|---|---|
| CI install check green | the latest run of the workflow `setup-check` on the default branch ended `success` in every job that ran (skipped jobs do not count) | `gh` is missing, has no rights or no remote, the run has not finished, or no workflow of that name exists |
| .env.example exists | the file is there | never |
| Lock files exist | every tracked `pyproject.toml` with dependencies has a `uv.lock` or `poetry.lock` beside it, every tracked `package.json` with dependencies has a `pnpm-lock.yaml`, `package-lock.json` or `yarn.lock`, and at least one lock file (a `go.sum`, `Cargo.lock`, `Gemfile.lock`, `composer.lock`, `bun.lock` or `npm-shrinkwrap.json` counts) is tracked. Files under the top `factory/`, and under `node_modules/`, `.venv/` or `vendor/` at any depth, do not count (a folder `pkg/factory/` does count) | never |

"With dependencies" means `[project].dependencies` or any dependency group that is not empty (`pyproject.toml`), or a non-empty `dependencies` or `devDependencies` (`package.json`). Only tracked files count; `node_modules` and `.venv` are never read. A manifest that cannot be parsed fails the check and is named. Lock and lint files are known for Python, JavaScript, Go, Rust, Ruby and PHP only. For other languages (Java and so on) these two checks are not verified: a project with only such files fails them until the names are added.

### Tests can be trusted

| Check | Passes when | Unknown when |
|---|---|---|
| Tests exist | a tracked file named `test_*.py`, `*_test.py`, `*.test.ts(x)` or `*.spec.ts(x)` exists outside `factory/` | never |
| Tests pass | the test command (`make test`, or `TEST_CMD`; see above) ends with exit code 0 | the tests were not asked for, there is no known test command, or the run did not finish (a `fail` when no test exists) |
| Unit tests within the limit | the tests passed and the run took at most `UNIT_TEST_LIMIT_SECONDS` | as above, or the tests failed, or no usable limit is set (a `fail` when no test exists) |
| Changed-line coverage is reported | `PRODUCT_PARTS` in `.factory/config.env` names a part and `REQUIRED_STEPS` holds `test` | never |
| Coverage has not fallen over ten runs | never yet | always: "no stored runs yet" (the store of runs is not built yet) |
| The gate has parts at this size | the tracked source is at most `GATE_PARTS_FROM_LINES` lines (100000 when missing or not a whole number above 0), or `GATE_PARTS` names parts that the gate can read. The reason, shown on a pass too, gives the share of source lines inside the parts' `PATHS`, and the number of files over 2 MB not read | never |
| Full gate within its time limit | the median time of the last ten full gate runs of the changed stage in the local log (`.factory/log/events.jsonl`) is at most `GATE_LIMIT_MINUTES`. Runs of the complete stage and runs that ran nothing are left out; lines from before stages count. A `pass` and a `fail` both give the median in minutes (one decimal), the run count and the limit, and both also give the median machine time when the lines hold `cpu_ms` | `GATE_LIMIT_MINUTES` is missing or not above 0, or the log has fewer than three such runs |

### Rules are written

| Check | Passes when | Unknown when |
|---|---|---|
| AGENTS.md under its target | the file is there, not empty, and has at most 150 lines | never |
| Guides exist | `docs/guides/` holds at least one `.md` file with text in it | never |
| Lint and format settings exist | a tracked `ruff.toml`, a `[tool.ruff]` table, an `eslint.config.*`, an `.eslintrc*`, a `biome.json`, a `.prettierrc*` or a golangci file (`.golangci.*` or `golangci.*`, as yml, yaml, toml or json). The same folders are left out as for lock files | never |
| Map names every top folder | `AGENTS.md` has a map (a `## Map` section, or the block of `make context-files`) that names every tracked top folder (outside `vendor/` and the like) as `` `name/` ``, and holds no `<fill in` | never |
| Folder context files are short | every tracked `AGENTS.md` below the top (outside `vendor/` and the like) has at most 60 lines and holds no `<fill in`; and a repository over the size limit of the gate-parts check has at least one | never |

### Docs exist

| Check | Passes when | Unknown when |
|---|---|---|
| Architecture | `docs/architecture.md` has more than 10 lines that are not empty and no line of the template left in it | never |
| Developer guide | the same for `docs/developer-guide.md` | never |
| User guide | the same for `docs/user-guide.md` | never |

The templates in `docs/template/` have no marker such as `<fill in`. A copy that was not written over keeps the copy note on top ("Copy this file to ...") and one instruction line under each heading. A document that still holds any non-heading line of its template (word for word) counts as not filled in. The template of the scored repository is read, or the starter's own when it has none.

### Safety

| Check | Passes when | Unknown when |
|---|---|---|
| Secret scan and package audit required | `REQUIRED_STEPS` in `.factory/config.env` holds `secret_scan` and `dep_audit` | never |
| Control files have an owner | `CODEOWNERS` (at the top, in `docs/` or in `.github/`; the first that exists) has a line with an owner for each of `/.github/`, and, when they exist, `/factory/` and `/.factory/config.env` | never |
| Branch protection is on | GitHub answers that the default branch is protected | `gh` is missing, has no rights (403), cannot reach a remote, or times out; it is a `fail` only when GitHub answers "HTTP 404" for a repository whose remote was read; any other answer (401, 403, a network error) is `unknown`, with gh's first line as the reason |

The owner check looks for these exact entries. It does not read the whole pattern language of `CODEOWNERS`: `.github/` or `/.github` count as `/.github/`; a broader pattern such as `*` does not.

A repository without `.factory/config.env` fails the checks that need it.

## The gate time limit

`GATE_LIMIT_MINUTES` in `.factory/config.env` is 15. The starter's full gate took 188 seconds on one machine, and `factory-check` took about seven minutes in CI on the demo project (three runs). The limit is twice the CI figure, rounded up to a five. It is advice only, like `UNIT_TEST_LIMIT_SECONDS`, and not verified per model or per machine: change it where it does not fit. `GATE_PARTS_FROM_LINES` (100000) is the size from which the gate should have parts (`docs/guides/large-code-bases.md`).

**On a large repository:** the four size checks read `AGENTS.md`, the folder `AGENTS.md` files, the tracked source files (only until the count passes `GATE_PARTS_FROM_LINES` when there are no parts; all of them, under 2 MB each, when there are parts, to give the share), and the local event log only. The events of CI come into the local log through `make logs-archive FROM_CI=yes`; this check does not read the archive. On Kubernetes the whole score took 2.8 s before parts were set and 3.5 s after (shared load), and went from 21 to 41 of 100.

## What `gh` is used for

`gh repo view` gives the owner, the repository and the default branch (run in the scored folder). `gh run list` and `gh run view` give the install check. `gh api` asks for the protection of the branch. Each call times out after 10 seconds. No token is printed or put on a command line. Any failure, timeout, missing program or unreadable answer makes the check `unknown`, never a `fail`, except the one 404 named above.

## What it cannot know

- Whether the tests are good. It sees that they exist, pass and are quick.
- Whether the docs are true. It sees that they are written over and not short.
- Whether the rules are followed, or whether CI really blocks a merge. It sees settings, not behaviour.
- The history of coverage. There is no store of runs yet.
- Anything `gh` could not say. Look at the `unknown` lines.
- A faster or slower machine than the one that set the limit.
