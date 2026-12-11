# Specs: the spec step, the review, the drift check

Back to the map: [SKILL.md](SKILL.md). The full story: `docs/guides/next.md` ("Spec first", "First specs for an existing project") and `docs/guides/checkers.md` ("The spec review in CI", "On this machine").

## The spec step

Every issue gets a spec before it is built. `make next` offers the spec step to an approver (a login in `QUEUE_APPROVERS`): the agent posts the spec as one issue comment that ends in `## Spec changes`. An approver adds `spec-approved`; the next `make next` builds it and copies `## Spec changes` into the spec files word for word. A change that alters no behaviour says `No spec change: <reason>` in the pull request description.

## Settings

| Line (`.factory/config.env`) | Meaning |
|---|---|
| `SPEC_DIR` | the folder of the specs; default `docs/specs` |
| `SPEC_RULES` | `on`: the gate's `spec_ids`, `spec_match` and `spec_change` steps run. `make specs-init` turns it on through its pull request |
| `DOCS_PATHS` | the project's documentation, which the docs checks read |
| `ARCHITECTURE_RULES` | the file of the team's architecture rules, for the checkers |
| `SPEC_REVIEW_WHERE` | where the spec review and the drift check run: `ci`, `machine` or `off` |
| `QUEUE_APPROVERS` | the GitHub logins whose approval counts; empty: no task is offered |
| `QUEUE_RISKS` | the risk labels a task may carry to be offered |
| `AGENT_LOGIN` | the agent's own GitHub login; never one of `QUEUE_APPROVERS` |
| `CHECKER_VENDOR` | a setup of another model family that answers the security checker of `/validate`; empty: off |
| `SECOND_REVIEWER`, `SECOND_REVIEWER_MODEL`, `CODE_MAY_LEAVE` | the second reviewer of `make cross-check` (a setup key, and optionally another model of it); `CODE_MAY_LEAVE=no` refuses a reviewer that sends the code to a hosted model |

## Where the review runs

- `ci`: the workflows run it when the repository variables `SPEC_REVIEW_ENABLED` and `DRIFT_ENABLED` are `yes`, with the secrets `CHECKER_MODEL_URL`, `CHECKER_MODEL_NAME` and `CHECKER_MODEL_KEY`.
- `machine`: an approver runs `make spec-review PR=<n>` (posts `factory/spec-review` on the head) and `make drift` (the weekly check; drifts become `from-drift` issues). The checker model is `CHECKER_MODEL_URL` and `CHECKER_MODEL_NAME` in `.factory/local.env`; its key is in `~/.config/factory/checker-key`. Both CI variables must be unset, or both places post. For the weekly check, a crontab line in the project folder: `23 4 * * 1  cd /path/to/project && make drift`.
- `off`: no review.

## First specs: `make specs-init`

For a project with no id-tagged specs. A person runs it: it makes the branch `specs-init` in a worktree, an agent writes one spec per area and tags the tests, and one pull request turns `SPEC_RULES=on`.
