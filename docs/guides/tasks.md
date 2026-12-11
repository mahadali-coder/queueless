# Tasks

Tasks live in GitHub Issues. The issues are the only copy of the task list. The project board is a view of the same issues: CI moves the cards, and nobody types a task twice. See `issues-and-board.md`.

How an idea becomes a merged change: [how-work-flows.md](how-work-flows.md).

Every task starts from an issue, set-up work too. The branch is named `<issue number>-<short name>`.

## One task

- One issue is one piece of work, small enough for one pull request.
- Use the "Task" template. Write acceptance points that can be checked with yes or no.
- A bigger piece of work gets a spec file first, and several issues that link to it.
- A task in a large repository names its starting points: the folders or files to read first, in the template's "Starting points". A large repository is one over the size limit of `make readiness` (`GATE_PARTS_FROM_LINES`, see `readiness.md`). Keep it a short list, not the whole tree: the AI tools find code by searching its text, and none has a symbol finder turned on (`tools.md`).

## Two parts of the template that decide how a task is built

**How we know it is done.** A command that says "done" or "not done": a test, or a score with a limit. An agent can work for hours alone on a task that has one, because it can see by itself how far it is. The person who writes the task chooses the command and makes sure it cannot pass while the work is wrong. A task without one is built with a person close by.

**Kind of work.** A person writes `routine` or `judgment`, or leaves it out: no kind label means `routine`. The agent suggests a kind label and a risk label when it writes the issue; it adds the labels the person agrees to, before the approval, or the person sets them on GitHub. An agent never picks them on its own.

| Mark | When | How it is built |
|---|---|---|
| `routine` | A known kind of work, and the "done" command exists | By an agent; a person reviews the pull request |
| `judgment` | A new idea, a small variation of a common thing, several unfamiliar parts together, or a design choice | A written design first: the spec step of `make next`, which names its design choices and the options not taken. A person reads it closely before `spec-approved` |

Why the second mark: agents are strong on work they have seen and on small steps with a strict "done". On new ideas they drift back to the common form, and they do not know the reasons behind the work unless someone writes them down.

## Labels

| Label | Meaning | Who sets it |
|---|---|---|
| `ready-for-factory` | A person approved this task for an agent. The only label a task needs to be offered; the build then waits for `spec-approved` | An approver, in a confirmed prompt or on GitHub |
| `blocked` | Cannot start until another issue is closed | Anyone |
| `from-production` | Created from an error or a user report | The reporting job |
| `from-drift` | Created by the weekly drift check: a spec or doc and main disagree | The `spec-drift` workflow |
| `risk-low`, `risk-medium`, `risk-high` | How careful the review must be. None means `risk-low` | A person, optional |
| `routine`, `judgment` | Known kind of work with a proof command, or a new idea a person reviews step by step. None means `routine`; a `judgment` task goes through `make next` too, and its spec is read closely before `spec-approved` | A person, optional |
| `spec-first` | No effect any more: every issue gets a spec step first. Still accepted | A person, optional |
| `spec-approved` | An approver accepted the spec comment | An approver |
| `in-factory` | A factory run holds this issue | `make next`, or the run that takes it |
| `needs-person` | The factory stops here; a person carries on | The run, or a person |
| `factory-hold` | Pause the factory run at the end of its step | A person |
| `review:none`, `review:style`, `review:defect` | What the person who merged found | The person who merges |

Approvers are the GitHub logins in `QUEUE_APPROVERS` (`.factory/config.env`), read by `make next` and by the queue. Empty means no task is offered. `QUEUE_RISKS` names the risk labels a task may carry to be offered (`risk-low risk-medium` by default).

Only `ready-for-factory` is needed to start; the spec step comes first, and the build then waits for `spec-approved`. A kind or risk label set before the approval counts as part of what was approved. Create the labels once in a new repository with `make labels`.

An agent never sets `ready-for-factory` by itself. A person decides what gets built: they say "I approve #n" to the agent and confirm in the prompt, or add the label on GitHub.

## From task to merge

1. A person tells the agent the idea; the agent writes the issue. A person approves it with `ready-for-factory`.
2. An agent builds it on a branch, with a test first. `make next N=<n>` takes that task (without `N`, the oldest) and starts the agent on it; see `next.md`.
3. The pull request uses the template: it says `Closes #n` (or `Refs #n`) and names its issue. The step, where `STEP_RECORD=on`, is on the commits.
4. A person reviews and merges.

## Progress record

On a project the issue number is the link. Where `STEP_RECORD=on` (the starter), a progress entry links to the issue number. It does not copy the issue text.
