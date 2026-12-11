# Set-up: `./factory-setup` and `./install.sh`

Back to the map: [SKILL.md](SKILL.md). The full story: `docs/guides/setup.md`, `docs/guides/installing.md` and `docs/guides/installing-into-a-repo.md`.

## Three commands, three jobs

- `./install.sh` sets up a machine: the tools, the hooks, the AI tool (`--setup <key>`). It is in the starter and in a project made from it.
- `./factory-setup` sets up a project. Its new-project path runs from a clone of the starter; `--ai` and `--add` also run in a project made from it.
- `factory/install --tool <tools> --repo <path>` adds the factory to a repository not made from the starter. It never commits.

## `./factory-setup` paths and flags

| Flag | What it does |
|---|---|
| (none) | the menu: new project, existing repository, update, production |
| `--new <name>` | turn this clone into the project `<name>` on GitHub; `--keep-history` builds on the starter's history |
| `--ai` | the Models stage alone: the mode (profile), the harness, the model you host, the checker model |
| `--add runner`, `--add agent-identity` | one part later: CI on a machine of your own; the agent's own GitHub login |
| `--existing`, `--update`, `--join`, `--renew-board-token`, other `--add` parts | not built yet (issue #292) |

The new-project path runs in stages: your machine, your project (name, example module, owner, licence, models), GitHub (repository, labels, CI runner, the spec review in CI, the board). It writes `.factory/config.env` and `.factory/local.env` and lists the shared lines before it writes them. Its summary ends with what is not set yet.

## Settings set-up leaves to you (`.factory/config.env`)

| Line | Meaning |
|---|---|
| `BOARD_OWNER`, `BOARD_PROJECT` | the project board; `make board` makes it (`docs/guides/issues-and-board.md`) |
| `BUDGET_DAY_USD`, `BUDGET_WEEK_USD`, `RUN_MAX_USD` | the spending limit; empty: no limit (`make budget`, `docs/guides/events.md`) |
| `BILLING` | `subscription` or `api`: how the report words the AI cost |
| `LOG_ARCHIVE_DIR`, `LOG_KEEP_DAYS`, `ARCHIVE_KEEP_MONTHS` | the event log archive of `make logs-archive` |
| `REPORT_DIR`, `ROADMAP_FILE`, `INFRA_COSTS_FILE` | the weekly report of `make report`: the folder that gets `<week>.md` (it stops without one), the file whose step IDs count per phase, and the file of infrastructure costs typed in by hand |

A teammate does not run `./factory-setup`: they clone the project, run `./install.sh`, sign in to the AI tool, then run `make next`.
