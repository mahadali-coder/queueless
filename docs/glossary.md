# Glossary

Words this repository uses in its own way. One line each, with where to read more.

- **Gate**: the one command that runs every check and says pass or fail (`make check`); hooks and CI run it too. See [the-gate.md](guides/the-gate.md).
- **Full mode, commit mode**: the gate's two main runs. Full mode runs every check (`make check`, CI, and the pre-push hook where `PRE_PUSH_STAGE=full`; by default the hook runs a fast stage); commit mode runs the fast checks of what is staged (before a commit).
- **Guard**: a hook of the AI tool that runs before each command and file write, and blocks an agent from writing control files and other protected paths. See [ai-tool-setup.md](guides/ai-tool-setup.md).
- **Control files**: the files that define the checks and the rules (`factory/`, `.github/`, `Makefile`, `AGENTS.md` and others). An agent proposes a change to them; the owner in `CODEOWNERS` approves it. The list is in `AGENTS.md`.
- **Checkers**: five read-only AI reviewers (spec, security, test, architecture, docs). Their verdict is advice; a person decides. See [checkers.md](guides/checkers.md).
- **Setup key**: the name of one AI tool on one model route, for example `claude-code`. `./install.sh --setup <key>` picks it. The keys are in `factory/ai-tools/setups.yaml`; see [choosing-a-setup.md](guides/choosing-a-setup.md).
- **Step ID**: (the starter's journal; a project has it only with `STEP_RECORD=on`) the name of one piece of recorded work, `P<phase>-S<step>`, for example `P2-S3`. Each step has a file `progress/steps/<step ID>.md`, and every commit ends with `Step: <step ID>`. See [recording-progress.md](guides/recording-progress.md).
- **Parts (product parts)**: the parts of the product the gate checks one by one: `backend`, `frontend` and `deploy`, named in `PRODUCT_PARTS` of `.factory/config.env`.
- **Gate parts**: in a large repository, folders with their own lint, type check and test commands; the gate runs only the parts a change touches. Off in the starter. See [large-code-bases.md](guides/large-code-bases.md).
- **The watch**: a scheduled GitHub workflow that looks at production every 15 minutes and turns what needs a person into a GitHub issue. Off until the owner turns it on. See [../deploy/watch/README.md](../deploy/watch/README.md).
- **The deployer**: the program on the host that starts the app's production and test copies. It is not in the starter (`deployer: "off"` in `deploy/service.yaml`). See [../deploy/README.md](../deploy/README.md).
- **Routing**: fixed rules that pick the model level for each kind of job (`make job`, `make routes`), in `factory/routing.yaml`. See [local-models.md](guides/local-models.md).
- **Routing roles, `coding` and `fast`**: the two local models a team can name. `coding` does the larger local jobs and `fast` the short ones (commit messages, pull request summaries). Which model plays each role is set in `.factory/local.env`; which role a level uses is a `ROUTE_` line of `.factory/config.env`. Never fixed in code.
- **Ready for factory**: the label `ready-for-factory` on an issue. Only a person sets it (in a confirmed prompt, or on GitHub); it means the task is approved for an agent. It is the only label a task needs to be offered; the build then waits for `spec-approved` on its spec comment. See [tasks.md](guides/tasks.md).
- **Changelog fragment**: a one-line file in `changelog.d/` (the product) or `factory/changelog.d/` (the factory layer) that each change adds where the setting asks for it (`CHANGELOG_RECORD=on`, `FACTORY_CHANGELOG_RULE=required`), so parallel pull requests never conflict. See [recording-progress.md](guides/recording-progress.md).
- **Frontier model, local model**: a frontier model is a large hosted model reached by sign-in or API key (for example `sonnet`, `opus`); a local model runs on the team's own servers. See [choosing-a-setup.md](guides/choosing-a-setup.md).
- **Setup**: one AI tool on one model route; its name is the setup key (above). See [choosing-a-setup.md](guides/choosing-a-setup.md).
- **Smoke test**: `make compat TOOL=<setup>`, a short real run that checks the guard, the hooks and the gate work inside one AI tool. A person runs it; a paid model spends tokens. See [ai-tool-setup.md](guides/ai-tool-setup.md).
- **Acceptance**: `make acceptance`, five points (install and check, guard, commit hook, `/validate`, smoke test) a setup must pass before it is called accepted. See [tools.md](guides/tools.md).
- **Scorecard**: a table of results per model or per checker (success rate, time, cost), made by `make eval-models`, `make eval-checkers` or `make compat-scorecard`. See [local-models.md](guides/local-models.md).
- **Hook**: a script that runs at a fixed moment. Git hooks run before a commit and before a push; AI tool hooks run before a command, after an edit or when the agent wants to stop. See [the-gate.md](guides/the-gate.md).
- **Stop loop**: an AI tool hook that sends the agent back to work when it wants to stop and the quick check (`check.sh --quick`) fails, at most twice; then it hands over to a person. See [ai-tool-setup.md](guides/ai-tool-setup.md).
- **Worktree**: a second checkout of the same git repository in its own folder (`git worktree`). `make next` builds each task in one.
- **Module**: one feature in its own folder of the backend and the frontend, with one registry line. See [code-skeleton.md](guides/code-skeleton.md).
- **Manifest**: `examples/<name>/manifest.yaml`, the list of every path and line a module added, so `make new-project` can remove it. See [code-skeleton.md](guides/code-skeleton.md).
- **Production kit**: the folder `deploy/`: images, Compose files, the TLS proxy, the watch and OpenObserve. The deployer is not included yet. See [deploy/README.md](../deploy/README.md).
- **OpenObserve**: an optional log, trace and alert server the app can send to. See [observability.md](guides/observability.md).
- **Changed stage, complete stage**: the two stages of the full gate. The changed stage checks what a change touches; the complete stage checks everything, before a merge or each night. See [the-gate.md](guides/the-gate.md).
- **Levels T0 to T4**: the routing levels, from T0 (a program, no AI) through T1 and T2 (local models) to T3 and T4 (frontier models). See [local-models.md](guides/local-models.md).
- **Route A, Route B**: the two ways tried to reach local models. Route A is Claude Code through the gateway; Route B is Qwen Code straight to the model servers. See [local-models.md](guides/local-models.md).
- **Spec first**: `make next` runs a spec step for every issue, and builds only after an approver sets `spec-approved`. The label `spec-first` is still accepted but changes nothing. See [next.md](guides/next.md).
- **Way branch**: a long-lived branch that collects several tasks before they go to `main`. `make start ... BASE=<branch>` starts a task from it. See [issues-and-board.md](guides/issues-and-board.md).
- **Advice only**: a result that informs a person but blocks nothing, such as the checker report or `make readiness`.
- **Not verified**: we did not see it work in a real run. The guides say so at each place.
