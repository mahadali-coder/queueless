# The gate: `make check`

Back to the map: [SKILL.md](SKILL.md). The full story, with every setting: `docs/guides/the-gate.md`. Errors and fixes: `docs/guides/troubleshooting.md`.

## What runs

- `make check` is the full mode of `factory/scripts/check.sh`, in its changed stage: secret scan, progress check, issue link, the spec steps, package audit, lint, type check, tests. Exit 0 is pass, 2 is fail. CI runs the same on every pull request: CI is the gate.
- The pre-push hook runs a fast stage (`PRE_PUSH_STAGE=fast`, the default): secret scan, progress, issue link, lint, type check and the tests the change affects; `PRE_PUSH_STAGE=full` runs the full check. Run `make check` once before you hand over: a push of exactly that commit, with a clean tree, then reuses the pass.
- `make check-complete` runs every gate part (the complete stage).
- `make check-changed` is the loop while you work: lint, type check, and only the tests the change can affect (pytest-testmon for Python, `vitest --changed` for the frontend; a changed lock file, `conftest.py`, settings file or module the tests start as a program runs that part's whole suite, and a test command with no map runs whole). It never replaces `make check`; CI runs every test.
- `TEST_WORKERS=<n>` in the environment sets how many processes run the factory's own tests (1: one after another). Without it they run in parallel only where the machine has spare cores.
- The git pre-commit hook runs a short form; the AI tool's hooks lint each edit and run a quick check when a session stops.
- Never skip a hook, weaken a check or edit the gate's files to get a change through. After three failed attempts at one problem, hand over to a person.

## Settings (`.factory/config.env`)

| Line | Meaning |
|---|---|
| `REQUIRED_STEPS` | the steps that must run; a required step with an empty command fails |
| `LINT_CMD`, `TYPECHECK_CMD`, `TEST_CMD`, `DEP_AUDIT_CMD`, `SECRET_SCAN_CMD` | the command of each step, run from the top of the repository |
| `PRODUCT_PARTS` | the parts of the factory's own skeleton the steps also check: `backend`, `frontend`, `deploy` |
| `FACTORY_TESTS` | when the factory's own tests run: `always` or `when-changed` |
| `PRE_PUSH_STAGE` | what the pre-push hook runs: `fast` (the default) or `full` |
| `ISSUE_LINK` | `required`: a pull request must name an open issue |
| `STEP_RECORD`, `CHANGELOG_RECORD` | `on`: a `Step:` line and a step file per commit; a changelog entry file per product change |
| `FACTORY_CHANGELOG_RULE` | `required` only in the starter: a change to the factory layer needs a factory changelog entry |
| `BASE_REF` | commits since this point are checked; `CHECK_BASE` in the environment wins for one run |
| `GATE_FILES` | settings files that CI takes from the default branch |
| `GATE_PARTS`, `GATE_ALL_PATHS` | parts of a large repository, each with `PART_<NAME>_PATHS` and its own commands |
| `COMPLETE_STAGE` | when CI runs every part: `before-merge` or `nightly` |
| `LINT_FILE_CMD`, `LINT_FILE_GLOB` | lint for one file after an edit, and the files it applies to |
| `UNIT_TEST_LIMIT_SECONDS`, `GATE_LIMIT_MINUTES`, `GATE_PARTS_FROM_LINES` | numbers `make readiness` compares; advice only |

The spec steps (`SPEC_RULES`) are in [specs.md](specs.md); the `routing` step reads the scorecard of [models.md](models.md).
