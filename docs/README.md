# docs

This is the one index of the docs. Every guide is listed once, in reading order. New here? Start with "Start here" in the [top README](../README.md), then read the first group below.

Other folders: specs in [specs/](specs/README.md), lessons in [notes/gotchas.md](notes/gotchas.md), decision notes in [decisions/](decisions/README.md), and the starting texts of a project's own docs in `template/`. Rules for agents are in [AGENTS.md](../AGENTS.md). For an agent that configures the factory, the factory skill `.claude/skills/factory/SKILL.md` maps every setting and make target to its guide, and helps a newcomer: what to do when something fails, the first day, and a day with `make next`. Words used in their own way: [glossary.md](glossary.md). What works today: [STATUS.md](STATUS.md).

## 1. Start

1. [setup.md](guides/setup.md): `./factory-setup`, the one script that turns a clone of the starter into your project on GitHub.
2. [installing.md](guides/installing.md): set up one machine with `./install.sh`, and how to undo it.
3. [accounts-and-costs.md](guides/accounts-and-costs.md): the accounts a team needs, and what costs money.
4. [how-we-work.md](guides/how-we-work.md): spec, plan, build, check, review.
5. [how-work-flows.md](guides/how-work-flows.md): from an idea to a merge: talk to the agent, approve, `make next N=<n>`.
6. [the-gate.md](guides/the-gate.md): `make check`, the hooks and CI. The one gate every change passes.
7. [troubleshooting.md](guides/troubleshooting.md): common errors and their fixes.

## 2. Daily work

Tasks have one main page, `issues-and-board.md`; `tasks.md` and `next.md` go deeper.

1. [issues-and-board.md](guides/issues-and-board.md): every task starts from an issue; `make start`, and the project board (`make board`).
2. [tasks.md](guides/tasks.md): what one task holds, its labels (`ready-for-factory`, `routine`, `judgment`, risk), and the way from task to merge.
3. [next.md](guides/next.md): `make next` takes the next approved task and starts an agent on it.
4. [recording-progress.md](guides/recording-progress.md): the step file and the changelog entry a change needs where `STEP_RECORD` and `CHANGELOG_RECORD` are `on`.
5. [code-skeleton.md](guides/code-skeleton.md): the backend and the frontend; add a route, a page or a module; start a real project; the release job.
6. [checkers.md](guides/checkers.md): the five AI checkers (`/validate`), a second reviewer (`make cross-check`), the spec review on each pull request, the drift check, and the review on this machine (`make spec-review PR=<n>`, `make drift`).
7. [architecture-rules.md](guides/architecture-rules.md): the team's rules that the architecture checker reads.
8. [data-rules.md](guides/data-rules.md): what may never go into a file: secrets, internal addresses, personal data.
9. [adding-a-tool.md](guides/adding-a-tool.md): how to add a program to `factory/tools.yaml`.

## 3. AI tools and models

Set-up asks how AI models work (Frontier only, Hybrid, Full local) at its Models stage; `./factory-setup --ai` asks it again and `make models` shows it: see "Models" in `setup.md`. The main page is `choosing-a-setup.md`; the other three go deeper.

1. [choosing-a-setup.md](guides/choosing-a-setup.md): the seven setups (which AI tool on which model) and their results.
2. [ai-tool-setup.md](guides/ai-tool-setup.md): Claude Code in this repository: the guard, the hooks, the stop loop.
3. [tools.md](guides/tools.md): what each AI tool finds by itself, and its accepted limits.
4. [local-models.md](guides/local-models.md): local models, the gateway (`make gateway`) and routing jobs to models.

## 4. Running the factory

1. [what-runs-where.md](guides/what-runs-where.md): your machine, GitHub Actions, a runner of your own, the host; the GitHub variables and secrets.
2. [ci-runner.md](guides/ci-runner.md): a CI runner on a machine of your own.
3. [events.md](guides/events.md): the event log, `make report` and `make budget`.
4. [weekly-review.md](guides/weekly-review.md): the weekly review of the numbers.
5. [observability.md](guides/observability.md): OpenObserve, the alerts and what the app sends.
6. [readiness.md](guides/readiness.md): `make readiness`, a score out of 100 for a repository (advice only).
7. [large-code-bases.md](guides/large-code-bases.md): a map and folder context files for a large repository.
8. [agent-identity.md](guides/agent-identity.md): the agent's own GitHub login, so GitHub's record shows who approved.

## 5. Other repositories and releases

1. [installing-into-a-repo.md](guides/installing-into-a-repo.md): put the factory layer into a repository not made from this starter.
2. [upgrade.md](guides/upgrade.md): move the factory layer to a newer version.
3. [releasing.md](guides/releasing.md): `make release-check` before a commit is shared, and how to make a release.
