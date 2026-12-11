# What runs where

The factory runs in four places. This page says what runs in each, and which GitHub settings it reads.

## The four places

| Place | What runs there |
|---|---|
| Your machine | `./install.sh`, the AI tool (Claude Code or another setup), `make check` and the git hooks (before a commit and before a push), `make dev`, `make next`, `make start`, `/validate`, `make report`. See [installing.md](installing.md) |
| GitHub Actions | The workflows in `.github/workflows/` (table below). They run on GitHub's runners, or on yours when `CI_RUNNER` is set |
| A runner of your own (optional) | The same workflows, on a machine of yours. See [ci-runner.md](ci-runner.md) |
| The deploy host (optional) | The production kit: the app's Compose project, the TLS proxy, OpenObserve. You start them by hand: the deployer is not included yet. See [deploy/README.md](../../deploy/README.md) |

## The workflows

| Workflow | Runs when | What it does |
|---|---|---|
| `factory-check` | Every pull request, every push to `main` | The full gate. See [the-gate.md](the-gate.md) |
| `setup-check` | A push to `main`, every night, and a pull request that can change the install | Installs everything on an empty Ubuntu 24.04 with `./install.sh`. Its job `person` runs `./factory-setup --new` as a person (no CI, a fake GitHub) on the release pull request, every night and by hand, in the starter only: in a project it is skipped ([the-gate.md](the-gate.md)). In the starter a failed nightly run of `person` or of the Linux job opens one issue, or comments on the open one (the job `nightly-issue`, issue #441). Its macOS job is off unless `CI_MACOS` turns it on (see below) |
| `factory-nightly` | Every night, and by hand | The complete stage of the gate, only when `COMPLETE_STAGE=nightly` and gate parts are set |
| `pr-notices` | Every pull request | Advice for the reviewer. Never fails |
| `spec-review` | A push to a pull request into the default branch, and a comment on a pull request, only while `SPEC_REVIEW_ENABLED` is `yes` | The spec and docs checkers read the change; posts the status `factory/spec-review`. See [checkers.md](checkers.md), "The spec review in CI" |
| `spec-drift` | Every Monday, and by hand, on `main` only, only while `DRIFT_ENABLED` is `yes` | The spec and docs checkers read main; a file that drifts becomes an issue labelled `from-drift` |
| `start` | A push to any branch but `main` | Marks that work on an issue has started; then `board` moves the card |
| `board` | Issues opened or labelled, pull request changes, and after `factory-check` and `start` | Moves the cards on the project board and posts the status comments. See [issues-and-board.md](issues-and-board.md) |
| `mutation` | Every week, and by hand | Mutation testing of the backend services. Advice only |
| `release` | After `factory-check` of a push to `main` (only where `FACTORY_RELEASE` is `on`), and by hand on `main` | Tags and publishes a release when the commit changes `factory/VERSION`, its `factory-check` run is green and `factory/RELEASE_TREE` fits. See [releasing.md](releasing.md) |
| `watch` | Every 15 minutes, only while `WATCH_ENABLED` is `yes` | Checks production and turns problems into issues. See [the watch](../../deploy/watch/README.md) |

## Repository settings

`./factory-setup` turns on "Automatically delete head branches" (`delete_branch_on_merge`) in the repository's general settings: a merged pull request's branch is deleted on GitHub. `make doctor` notes when it is off; an admin turns it on with `gh repo edit --delete-branch-on-merge`. In a clone, `git fetch --prune` drops the names of branches deleted on GitHub.

## GitHub variables and secrets

Set them in the repository's settings on GitHub ("Secrets and variables", "Actions"), or with `gh variable set` and `gh secret set`. Never put a secret's value in a file or on a command line.

| Name | Kind | Read by | What it is |
|---|---|---|---|
| `CI_RUNNER` | Variable | Every workflow but `release` | The runner label to use. Empty: GitHub's `ubuntu-24.04`. The release job always runs on GitHub's machine |
| `CI_MACOS` | Variable | `setup-check` | Turns the macOS job on: `release` runs it on the release pull request only (a title that starts with `Release `), `on` also on `main` and every night. No variable (the default), `off` or any other value: off. The starter's own repository sets `release` |
| `FACTORY_RELEASE` | Variable | `release` | `on`: a merge into `main` that changes `factory/VERSION` releases itself once its `factory-check` run is green. Only the starter's own repository sets it; a project leaves it unset, so merging a starter release never tags the starter's version there |
| `BOARD_ENVIRONMENT` | Variable | `board` | The GitHub environment that holds `BOARD_TOKEN`, where your plan has environments |
| `BOARD_TOKEN` | Secret | `board` | A fine-grained token that can change the project board |
| `WATCH_ENABLED` | Variable | `watch` | `yes` turns the watch on |
| `ALERT_OWNER` | Variable | `watch` | The person the watch's issues are assigned to |
| `APP_FEEDBACK_URL` | Secret | `watch` | The app's address (the frontend's) |
| `APP_FEEDBACK_TOKEN` | Secret | `watch` | The backend's `FEEDBACK_READ_TOKEN`, so the watch can read the app's errors |
| `APP_MODEL_URL`, `APP_MODEL_NAME`, `APP_MODEL_KEY` | Secrets | `watch` | Optional: a model that adds a guess (which module, which commit) to each error issue. Without them the errors still become issues |
| `SPEC_REVIEW_ENABLED` | Variable | `spec-review` | `yes` turns the spec review on |
| `DRIFT_ENABLED` | Variable | `spec-drift` | `yes` turns the weekly drift check on |
| `CHECKER_MODEL_URL`, `CHECKER_MODEL_NAME`, `CHECKER_MODEL_KEY` | Secrets | `spec-review`, `spec-drift` | The checker model, an OpenAI-style endpoint. Without them the review fails with "could not be asked" whenever a checker is needed |

The release job uses only GitHub's own token. It always runs on GitHub's `ubuntu-24.04` (which has `gh`), never on a runner of your own: `CI_RUNNER` does not move it.

The settings of the gate itself are not on GitHub: they are in `.factory/config.env`. See [the-gate.md](the-gate.md), "Settings".
