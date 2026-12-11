---
name: factory
description: "A map of the factory layer and a guide for newcomers: where each setting lives, what each make target does, which guide answers which question, what to do when something failed, and the make next day. Use it when asked to configure or customise the factory, how the factory works, which setting does something, or what a make target does; when something failed (the gate, a push, the guard, make next, make doctor); when someone says I'm new or asks what next; and when asked to explain what happened."
---

# The factory

The factory layer is `factory/` and a few files at the top of the repository: the gate, the guard, the checkers, `make next`, and the model settings. This skill is a map. Read the one guide your question needs, not all of them.

**Teach, then act.** When a person asks "why", "explain" or "what now", say in plain words what happened and why, name the guide that says more, and give the one command. The rules below stay: you never edit control files, never push, and give a person the command for a person-only command.

The guides are in `docs/guides/` of the starter. A project made from the starter has them too. A repository that got the factory with `factory/install` has no `docs/`: read the guides in your clone of the starter.

## Control files: explain, write the lines, hand them over

`.factory/config.env`, `AGENTS.md`, `Makefile`, `CODEOWNERS` and everything in `factory/`, `.github/`, `.githooks/` and `.claude/` are control files. `.factory/local.env` belongs to one machine. You never edit these files. When a person wants a setting changed:

1. Explain what the setting does, from its guide.
2. Write the exact lines: the file, and each whole `NAME=value` line.
3. Hand them to the person. They change the file; a control file goes in by pull request, and the owner in `CODEOWNERS` approves it.

Some commands write these settings for a person: `make models PROFILE=<name>` and `./factory-setup --ai`. They, and `make spec-review`, `make drift` and `make specs-init`, are for a person's own terminal (most refuse in an agent's shell): give the person the command, do not run it.

## Where each setting lives

| File | Holds | Detail |
|---|---|---|
| `.factory/config.env` | The project's settings, shared and committed: the gate, the specs, the models, the queue, the board, the budget | [gate.md](gate.md), [specs.md](specs.md), [models.md](models.md), [setup.md](setup.md) |
| `.factory/local.env` | This machine only, never committed: the model you host, the gateway, the checker model. Its template is `.factory/local.env.example` | [models.md](models.md) |
| `factory/routing.yaml` | Which kind of job goes to which level (T0 to T4). It names no model | [models.md](models.md) |
| `factory/profiles/*.env` | The three model profiles: `frontier`, `hybrid`, `local` | [models.md](models.md) |

Every line of `.factory/config.env` and its meaning: `docs/guides/the-gate.md`, "Settings".

## Make targets

In every project (`factory/factory.mk`):

| Target | What it does |
|---|---|
| `make setup`, `make doctor` | Install the tools; check this machine and the settings |
| `make check`, `make check-complete`, `make check-changed` | The gate: the changed stage; every part; fast feedback while working, only the affected tests ([gate.md](gate.md)) |
| `make progress-check` | The step records of the branch's commits (where `STEP_RECORD=on`) |
| `make start`, `make next`, `make labels` | Start work on an issue; take the next approved task; make the labels |
| `make specs-init`, `make spec-review`, `make drift` | First specs; the spec review and the drift check on this machine ([specs.md](specs.md)) |
| `make models`, `make ai-tools-local` | The model profile ([models.md](models.md)); this machine's local-model tool files |
| `make readiness`, `make context-files` | The readiness score; context files for a large repository |
| `make changelog-release`, `make release-check` | Move the changelog entries under a version; check one commit before a release |
| `make release` | The starter only, `VERSION=x.y.z` (and `STEP=<step>` where STEP_RECORD=on): every preparation step of a release in two commits; the release job tags after the merge (`docs/guides/releasing.md`) |
| `make remove-example` | Take out the example modules after the first feature |

Only in the starter and in a project made from it (its `Makefile`):

| Target | What it does |
|---|---|
| `make test-factory`, `make ai-tools`, `make new-project` | The factory's own tests; write `.claude/` and `.agents/skills/`; turn the starter into a project |
| `make gateway`, `make gateway-down`, `make gateway-check` | The gateway for local models: start, stop, ask each model once |
| `make routes`, `make job`, `make eval-models`, `make usage-local` | The routing table; run one job; compare models; log a local run |
| `make compat`, `make trial`, `make acceptance`, `make compat-scorecard` | Try an AI setup for real (spends tokens); the scorecard |
| `make eval-checkers`, `make eval-checkers-claude`, `make cross-check` | Test the checkers; a second reviewer |
| `make board`, `make pr-events`, `make event`, `make report`, `make budget` | The board; the event log; the weekly report; the spending limit |
| `make logs-archive`, `make logs-restore-test` | Archive the event log; read the archive back |

## Which guide answers which question

| Question | Read |
|---|---|
| Something failed: the gate, a push, the guard, `make next`, `make doctor` | [troubleshooting.md](troubleshooting.md), `docs/guides/troubleshooting.md` |
| I'm new: what to run first, how to make or take an issue, where am I | [first-day.md](first-day.md), `docs/guides/how-work-flows.md` |
| What next: the spec, the approval, the build, the push, review comments | [next-day.md](next-day.md), `docs/guides/next.md` |
| Set up a project, or change its models later | [setup.md](setup.md), `docs/guides/setup.md` |
| Which model does which job, the profiles, a model you host | [models.md](models.md), `docs/guides/local-models.md` |
| Which AI tool to use, and its files | `docs/guides/choosing-a-setup.md`, `docs/guides/ai-tool-setup.md` |
| What the gate runs, its settings, why it failed | [gate.md](gate.md), `docs/guides/the-gate.md`, `docs/guides/troubleshooting.md` |
| Specs, the spec review, the drift check | [specs.md](specs.md), `docs/guides/checkers.md`, `docs/guides/next.md` |
| Issues, the board, the queue, `make next` | `docs/guides/issues-and-board.md`, `docs/guides/tasks.md`, `docs/guides/next.md` |
| Events, costs, the budget, the weekly report | `docs/guides/events.md`, `docs/guides/weekly-review.md` |
| Add the factory to another repository, or upgrade it | `docs/guides/installing-into-a-repo.md`, `docs/guides/upgrade.md` |
| Every guide, in reading order | `docs/README.md` |
