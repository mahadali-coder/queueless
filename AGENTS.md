# Rules for agents

These rules apply to every AI agent and every person working in this repository. The repository is a starter for a product: a small backend and frontend, with one example module that a new project keeps as a reference until `make remove-example`. See `docs/guides/code-skeleton.md`. Set up a machine with `./install.sh` once; when a tool is missing, run `make doctor`, which names the fix.

## First rules

- Never push and never open a pull request. In a build session that a person started with `make next` (prompt `factory/next/build-prompt.md`, task file `.factory/next/issue-<n>.md` in this worktree) the agent never pushes either: it commits and writes the pull request body, and after the session `make next` pushes and opens the pull request when the person says yes. A spec session never pushes. See `docs/guides/next.md`.
- Never write a secret, an internal address, a customer name or personal data in any file. See `docs/guides/data-rules.md`.
- Never skip a hook or a check to get a commit through.
- Never force push, and never reset the main branch.
- Never edit a control file (list below). Never work around the guard that blocks it.

## Map

| Folder | What it is |
|---|---|
| `backend/` | The API of the product (Python, FastAPI). Its own rules: `backend/AGENTS.md` |
| `frontend/` | The web pages of the product (TypeScript, Next.js). Its own rules: `frontend/AGENTS.md` |
| `deploy/` | The production kit: the images, the app's Compose file, the service file (`deploy/service.yaml`), the TLS proxy (`deploy/proxy`), the watch (`deploy/watch`) and OpenObserve (`deploy/observe`). The deployer is not written yet. Its tests are in `deploy/tests`; `make test` runs them (the part `deploy` of `PRODUCT_PARTS`). A change here needs the review of the owner in `CODEOWNERS` |
| `examples/` | The example module: copy its shape for a new feature; its manifest lists its files. Not product code |
| `docs/`, `progress/`, `training/`, `changelog.d/` | Guides, specs and doc templates; the progress record; training material (empty for now); one file per product change |
| `factory/`, `.github/`, `.githooks/`, `.claude/`, `.agents/`, `.codex/`, `.qwen/`, `.opencode/` | The checks, the checkers, CI and the tool settings (`.agents/` holds the `/validate` skill for Codex; `.codex/` its committed safe settings; `.qwen/` and `.opencode/` are made on each machine by `make ai-tools-local` and ignored by git). Not the product. Control folders |
| `.factory/` | Settings and working folders. Its control files are `config.env`, `local.env`, `machine.json`, `gitleaks.toml` and `gitleaks-baseline.json`, and the folder `log/`. `.factory/next/` (task and spec files of `make next`) and `.factory/reports/` (checker reports) are working folders: you may write there |

Search for a function before you write a new one: the code may already have it.

## Who decides

- People decide what to build. A feature starts from a written spec that a person approved.
- Agents build, test and report. An agent does not approve its own work, and never posts an override of the spec review (`I approve the override: <reason>`), not even when asked.

## How we work

1. Spec, then plan, then build, then check. Every change updates its specs first: a feature, a bug fix and a small task alike change their points in `docs/specs/` before the code, in the same pull request; a change that alters no behaviour says `No spec change: <reason>` in the pull request description. In a `make next` build, copy the approved spec comment's `## Spec changes` into the spec files word for word, and change nothing else there. See `docs/guides/how-we-work.md` and `docs/specs/README.md`.
2. Write the test before the code it covers. Tag each test with the ids of the spec points it proves, in a comment `spec: <ID>` (for example `# spec: MSG-2`).
3. A feature is not done until its part of the docs is updated. A new project starts its docs from docs/template/.
4. Run `make check` before you say a task is done. See `docs/guides/the-gate.md`.
5. Before you ask for review, run the checkers (`/validate` in Claude Code and OpenCode, `$validate` in Codex) and read their report. Their verdict is advice; a person decides. See `docs/guides/checkers.md`.
6. Done means: the test came first, `make check` passes, the step file and the changelog entry are there (where `STEP_RECORD` and `CHANGELOG_RECORD` are `on`: the starter; a project has neither unless it switches them on), the docs are updated, the checker report was read, and the pull request says `Closes #n` (where `STEP_RECORD=on` the commits carry the `Step:` line).
7. Where `CHANGELOG_RECORD=on` (the starter; a project that ships versions to its customers may turn it on), a change to the product adds a file `changelog.d/<issue>-<short-name>.md` (the issue number, then lowercase words joined by `-`, for example `42-login-page.md`): one line that starts with `- `. Where `FACTORY_CHANGELOG_RULE=required` (the starter), a change to a file the installer copies adds one in `factory/changelog.d/`. One file per change, so parallel pull requests never conflict. See `docs/guides/recording-progress.md`.

## Progress

This section applies where `STEP_RECORD=on` (the starter). A project links by issue number: the branch `<n>-<short name>` and `Closes #<n>`.

- Only where `STEP_RECORD=on`: every step gets its own file `progress/steps/<step ID>.md`, which holds its progress entry (the block of `progress/PROGRESS.md`), written before the check for that step runs. No shared list or record gets a line.
- Only where `STEP_RECORD=on`: every commit ends with a line `Step: P<phase>-S<step>` (a letter may follow, for example `P6-S5b`). The step ID is the issue's `Step:` line; if the issue has none, ask a person. The empty commit that `make start` makes carries one too: `Start #<n>`, an empty line, `Step: P<phase>-S<step>`. With `STEP_RECORD` off (a project's default) there is no step ID: never ask for one.

## Tasks

- Tasks live in GitHub Issues. See `docs/guides/tasks.md`.
- An issue before any code, set-up work too. Name the branch `<issue number>-<short name>`; a person starts the work with `make start ISSUE=<n> NAME=<short-name>` (add `STEP=<step>` where `STEP_RECORD=on`), or, for an approved issue, `make next N=<n>` (for the push rule, see "First rules"). The pull request says `Closes #n` (closed on merge) or `Refs #n` (left open; it overrides the branch's number). Only CI moves cards and posts on the board; an agent never does. See `docs/guides/issues-and-board.md`.
- Only a person sets ready-for-factory (and `spec-approved`): through a prompt the person confirms, or on GitHub. The agent never sets either label by itself.

## What a person says, and what you run

A plan ends as issues, one per task. Never build a plan in the same session.

| The person says | You run | You tell them |
|---|---|---|
| "I have an idea" | Brainstorm with them (the superpowers skills, if installed). No command. | The idea in short, and the question that is still open. |
| "make it an issue" | `gh issue create --repo <owner/repo> --title <title> --body-file <file>`, the body with the headings of `.github/ISSUE_TEMPLATE/task.md` (what to build, how we know it is done, spec). | The issue link. Suggest a kind label (`routine` or `judgment`) and a risk label, one line of reason each. Add the labels the person agrees to (`gh issue edit n --add-label <label>`), before the approval; or they set them on GitHub. Never add `ready-for-factory`. |
| "what is ready" | `make next WHY=yes` | Which issues are offered, and for the others the one reason each. |
| "why is #n not offered" | `make next WHY=yes` | The one reason for #n, in plain words, and what to do about it. |
| "I approve #n" / "I approve the spec on #n" | `gh issue edit n --add-label ready-for-factory` (or `spec-approved`) | Claude Code asks the person to confirm in a prompt. If it is blocked (other permission modes, Codex), tell them to add the label on GitHub. |
| "build #n now" | Nothing. You cannot start it. | Run `make next N=<n>` in a terminal. It starts a new session. |
| "give #n back" | `make next FREE=<n>` | The claim is removed; say if a branch with work was kept. |
| "I approve the override: <reason>" | Nothing. Only a person posts it, as a comment on the pull request on GitHub. | Write it on the pull request yourself. It counts only from an approver, after the latest push, and never edited. See `docs/guides/checkers.md`, "The override". |
| "status" | `gh issue list`, `gh pr list`, `gh run list` (and `make board` if a board is set up) | The board, the open pull requests and CI, in a few lines. |

## Tools

- Do not use a tool that is not in `factory/tools.yaml`. To add one, see `docs/guides/adding-a-tool.md`.

## Control files

These files define the checks and the rules: everything in `factory/`, `.github/`, `.githooks/`, `.claude/`, `.qwen/`, `.opencode/`, `.codex/` and `.agents/`, plus `.factory/config.env`, `.factory/local.env`, `.factory/machine.json`, `.factory/gitleaks.toml`, `.factory/gitleaks-baseline.json`, `opencode.json`, the root `AGENTS.md`, `Makefile`, `bootstrap.sh`, `install.sh`, `factory-setup` and `CODEOWNERS`.

An agent does not edit them directly. It proposes the change in a pull request, and the owner named in `CODEOWNERS` approves it. When a person wants an agent to change one, see `docs/guides/ai-tool-setup.md`, "Changing control files".

## Folder rules

Before you change a file, read the AGENTS.md of its folder and of each folder above it, if there is one.

Rules for one folder live in that folder's own `AGENTS.md`, for example `backend/AGENTS.md`. Keep this file for rules that apply everywhere.

## When stuck

After three failed attempts at the same problem, stop and hand over to a person with what you tried.

## Lessons

Read `docs/notes/gotchas.md` before starting. Add to it when you learn something the hard way.
