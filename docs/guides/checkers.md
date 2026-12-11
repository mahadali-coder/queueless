# Checkers

## For agents

- Run the checkers before you ask for review: `/validate` in Claude Code and OpenCode, `$validate` in Codex. Give a spec path when you have one.
- Exit 2 from `prepare` means the gate failed or there is nothing to check: fix that first.
- The report is advice. Fix each FAIL, or leave it for a person and say so in the pull request. Do not decide by yourself that a finding is wrong.
- A WARN is for the person to read.

## What they are

Five AI checkers read a change and report what they find. They only read. They never edit a file. The main session, or a person, makes the fixes.

| Checker | What it checks |
|---|---|
| spec | Each acceptance point in the spec: met, missing, or extra. Also each point of any spec file in `SPEC_DIR` that the change made untrue |
| security | Secrets, injection, login and permission mistakes, risky new packages. Every finding must quote the code, or it is dropped |
| test | New code has tests; no test deleted, weakened or skipped; the test was committed before the code it covers, where the history shows it |
| architecture | The team's own rules in `docs/guides/architecture-rules.md`, each written so the answer is true or false |
| docs | Each sentence of the docs (the files `DOCS_PATHS` names: in a new project the project's own `README.md docs/architecture.md docs/developer-guide.md docs/user-guide.md`, set by `factory-setup`; in the starter itself `README.md docs/guides`) that the change made untrue. Every finding must quote the sentence, or it is dropped |

Each checker is one prompt file in `factory/validators/`: `spec.md`, `security.md`, `test.md`, `architecture.md`, `docs.md`.

Each prompt names a level, not a model:

| Level | Checkers |
|---|---|
| `strongest` | spec, security, docs |
| `mid` | test, architecture |

The file `factory/validators/models.yaml` says which model a level means for each AI tool. For Claude Code the agent files ask for `opus` (strongest) and `sonnet` (mid). That is what the file asks for. Which models answer on your machine can differ; see "The checkers in Claude Code".

## What their verdict is worth

A verdict of `/validate` is advice for the author and the reviewer. No CI job depends on it. The spec and docs checkers also run in CI, in their own workflow: there a FAIL makes the commit status `factory/spec-review` fail (see "The spec review in CI"). Nothing blocks the merge button: a person can still merge a red pull request.

The process rule: a task is closed when the gate passes **and** a person has read the checker report. A `FAIL` needs a fix, or an override that a person records in the pull request.

How often they are wrong, in our own test (see "Testing the checkers"; 18 easy cases, 3 repeats, through Claude Code, run of 2026-10-13):

| Checker | Defects caught | False alarms on clean cases |
|---|---|---|
| spec | 6 of 6 | 3 of 15 |
| security | 6 of 6 | 0 of 15 |
| test | 6 of 6 | 0 of 15 |
| architecture | 9 of 9 | 0 of 15 |

So the spec checker raised an alarm on one clean run in five. Read a finding before you act on it.

The same test with 16 cases gave other numbers on 2026-10-07, in two runs that were the same in every way: spec 4 of 12 and 3 of 12 false alarms, test 3 of 12 and 2 of 12, security one invalid answer in one of the runs. So a change of one or two points between two runs is not a signal.

The architecture checker has three more defect runs: the rule against writing again what the code already has got a case of its own. In a first run of that rule the checker answered "cannot decide" on 2 of 15 clean runs, because in these cases it sees only the change and not the rest of the code. The rule now says that with no existing function to name there is no finding.

## How to run them

The script is `factory/scripts/validate.sh`. It has four commands:

| Command | What it does | Exit code |
|---|---|---|
| `validate.sh prepare` | Runs the gate, finds the spec, saves the change | 0 ready; 2 when the gate failed or there is nothing to check |
| `validate.sh collect <checker>` | Reads one checker's answer and saves it in a fixed form | 0 |
| `validate.sh report` | Writes the report and one event, prints six lines | 0, whatever the verdicts are |
| `validate.sh ask <checker> [--setup <key>]` | Asks one checker of a setup's read-only reviewer in a new session, then saves and collects its answer (for Codex, and for a checker on the `ask:` line). See [Choosing the reviewer](#choosing-the-reviewer-of-validatesh-ask) | 0; 1 when that checker did not run (the report shows it as WARN); 2 for a wrong call |

Options: `--task <number or name>` before the command, and `--spec <path>` after `prepare`. Without `--task`, the name is `FACTORY_TASK_ID`, or else the branch name. A slash in a branch name becomes a dash.

If the gate fails, `prepare` stops. No checker runs and no AI tokens are spent.

The script keeps its working files in `.factory/reports/<task>-validate/`:

| File | Holds |
|---|---|
| `change.diff` | The change: from the point where the branch left main to the files on disk |
| `spec.md` | The spec, when one was found |
| `specs.md` | Every spec file in `SPEC_DIR`, when a spec was found |
| `docs.md` | The files `DOCS_PATHS` names. When there are none, the docs checker is WARN with the note "no docs files" |
| `input.json` | The task name, the spec, the rules file, and the checkers to run |
| `<checker>.raw.txt` | The whole answer of a checker, saved unchanged by the main session |
| `<checker>.json` | The answer after the script has read it |

The report is `.factory/reports/<task>-validate.md`. The six-line summary is one heading line and one line per checker, for example:

    validate 42: gate pass. Advice only; see .factory/reports/42-validate.md
    spec         PASS 0 finding(s)
    security     FAIL 1 finding(s)
    test         PASS 0 finding(s)
    architecture WARN 0 finding(s)  (this checker did not run)
    docs         PASS 0 finding(s)

The steps for an AI tool are in `factory/validators/validate.md`. In Claude Code the command is `/validate` (see the last section).

With Codex, the checkers run with the person's own sign-in of another setup, read-only, from a clean copy, outside the Codex session.

## How the spec is found

Three ways, in this order:

1. The path given with `--spec`. A path that does not exist is an error.
2. The spec linked from the task. The task is a GitHub issue; the script reads its `## Spec` section and looks for a path to a file in this repository. An issue that says "this issue is the spec" and has its own `## Acceptance points` is used as the spec. This way needs the `gh` command and a task number; without them it is skipped.
3. The newest file in the spec folder (`SPEC_DIR`, by default `docs/specs/`). Newest means the newest commit that touched the file. A file with changes that are not committed yet counts as newest.

If no spec is found, the spec checker does not run. Its line in the report is `WARN` with the note `no spec`.

If `ARCHITECTURE_RULES` is empty, there are no rules to check against. The architecture checker then gives `WARN` with one low finding "no architecture rules", and the result counts as valid, in each way it runs: in the session (its prompt asks for this when there are no rules), with `validate.sh ask architecture` (the note `no rules file`; no tool is asked, exit 0) and in `make cross-check` (the same note). A rules file that is named but does not exist or cannot be read is a mistake, not "no rules": `validate.sh ask` and `make cross-check` record that the checker did not run (not valid), with the file's name. Write the rules file to get real advice: see `architecture-rules.md`.

## The answer format

Each checker answers with one JSON object:

    {"validator": "spec|security|test|architecture",
     "verdict": "PASS|WARN|FAIL",
     "findings": [{"severity": "high|medium|low", "file": "", "line": 0, "issue": "", "evidence": ""}]}

The script reads the answer, not the model. It finds the JSON object even when it sits inside a code block with text around it. When the answer holds more than one JSON object with a verdict and they do not say the same, the answer is broken: the script does not guess which one is meant. Several objects that agree work as one.

- An answer that breaks the format becomes `WARN`, with the reason. It is counted as invalid: the checker gave no advice. It did not find a defect.
- **The evidence rule.** A security finding is dropped when its `evidence` is empty, or when the quoted code is not in the change. The report shows how many were dropped.
- A `FAIL` with no finding left becomes `WARN`.

## Limits

- A checker is a model. It can be wrong in both directions: it can miss a real defect, and it can report one that is not there.
- The change under review can hold text that tries to steer a checker, for example "ignore the rules above". That is why checkers only read, and why a person can override a stop of the spec review in CI. The worst result is a wrong report, a wrong red status, or a wrong green: a person still reads the change. The evidence rule drops an invented quote, but it cannot add a finding that the checker left out.
- New files that git does not track are not in the change. `prepare` prints a note when there are any. Run `git add` first if they belong to the change.

## The event

`report` writes one `validate_result` event to `.factory/log/events.jsonl`. It holds the gate result, whether a spec was found, and for each checker the verdict, the number of findings per severity, the number dropped, and whether the answer was valid. It never holds the text of a finding, a prompt or a model's answer. The whole format is in `docs/guides/events.md`.

## The spec review in CI

The workflow `spec-review` (`.github/workflows/spec-review.yml`) runs the spec checker and the docs checker on each push to a pull request into the default branch. It posts one commit status on the head commit, `factory/spec-review`: `success`, `failure` or `pending`. It is not part of the gate: an override is a comment, and a comment never runs `factory-check` again.

### Turning it on

The owner does these steps once. Nothing runs, and no status is posted, until the variable is `yes`. `./factory-setup` asks for steps 2, 3 and 5 ("Spec review in CI") when it makes a new project; on an existing repository do them by hand. `make doctor` notes when `SPEC_RULES=on` and the review is off.

1. Turn on the spec rules of the gate: `SPEC_RULES=on` in `.factory/config.env`. On a project that has no id-tagged specs yet, run `make specs-init` and merge its pull request instead (see `next.md`).
2. Set the repository variable: `gh variable set SPEC_REVIEW_ENABLED --body yes`. Any other value is off.
3. Add three repository secrets for the checker model, an OpenAI-style endpoint: `CHECKER_MODEL_URL` (the address before `/chat/completions`; `https://`; `http://` only to `127.0.0.1`, `localhost`, `[::1]` or, with a warning, a private address in 10/8, 172.16/12, 192.168/16 or fd00::/8; a host name is checked by what it resolves to, at each call), `CHECKER_MODEL_NAME` and `CHECKER_MODEL_KEY`. Run `gh secret set CHECKER_MODEL_KEY` and paste the value at its prompt. Never put a value on a command line or in a file.
4. Check that `QUEUE_APPROVERS` (and `AGENT_LOGIN`, if the agent has its own login) is set in `.factory/config.env` on main. The judge reads them there. Without a separate agent login ([agent-identity.md](agent-identity.md)) the agent works with your own login, which is in `QUEUE_APPROVERS`, so the judge cannot tell its comment from yours: the override then rests on the guard alone. The guard blocks the agent's override comment, also one whose text comes from a file or a substitution. `make doctor` says so while `SPEC_REVIEW_ENABLED` is `yes` and `AGENT_LOGIN` is empty.
5. For the weekly drift check: `gh variable set DRIFT_ENABLED --body yes`, and run `make labels` once, so the label `from-drift` exists.

### What it reads

Two jobs, split at the rights boundary as in `watch.yml`:

- **`read`** holds the model secrets and may only read the code. It runs main's `factory/scripts/spec_review_read.py`, with main's prompts and main's settings (`SPEC_DIR`, `DOCS_PATHS`), on the change. It never runs a command of the change. The checkers see only the change to product files, spec files and docs files, never `factory/`. Product files are the starter's product paths (`backend/src/`, `frontend/`, `deploy/`; `factory/scripts/product_paths.py`). In a repository with another layout no file is a product file, so the review reads only spec and docs files, and a spec change is never missing. A change to no product, spec or docs file passes with "nothing to review: no product file changed". The spec checker gets every spec file; the docs checker gets every docs file. When that is more than 120,000 characters, the docs are cut first to the docs files the change touches (the note says so), then the spec files to those the changed tests and the approved spec comment name; only when that is still too much is the answer `too_large`. `make doctor` notes when the docs alone pass the limit. It writes `review.json`.
- **`judge`** holds no model secret. It runs main's `factory/scripts/spec_review_judge.py` with plain `python3` on `review.json` and the pull request's comments, and posts the status.

Each push makes up to two model calls. Only findings that quote the material count (the evidence rule).

### When the status fails

- A spec or docs finding of severity high or medium. Low findings pass, with a count in the description.
- **A spec change is missing:** a product file changed (`product_paths.is_product`), no file under `SPEC_DIR` changed, and the pull request description has no line `No spec change: <reason>`. The line must be in the description: the review does not read it from the spec comment of the issue. If you add it later, edit the description, then post any comment on the pull request: the judge reads the description as it is now.
- The change is too large to read: more than 120,000 characters of change, spec files and docs files, even with only the spec files that the changed tests name.
- The review could not run: the model cannot be asked, an answer broke the format, a spec or docs file is a link, or a bot changed more than dependency files. A bot that changed only dependency files (`uv.lock`, `pyproject.toml`, `package.json`, the lock files, `requirements*.txt`, `.github/workflows/`, `.github/dependabot.yml`) passes with no call.
- The review comes from a fork, or a comment found that the change edits `spec-review.yml`, or the review cannot be tied to exactly this pull request.
- The judge itself broke: it posts `failure` with "the spec review judge failed".

**A missing status counts as not passed.** No status is posted while `SPEC_REVIEW_ENABLED` is not `yes`, for a pull request into another branch, when a step fails before the judge knows the head commit, and on a fork's own run (see the limits).

### The override

When a stop is wrong, a person in `QUEUE_APPROVERS` writes a comment on the pull request whose first line is:

    I approve the override: <reason>

The comment starts the judge again. It counts only when all of these hold:

- The first line starts with `I approve the override:` and has a reason after the colon.
- The author is in `QUEUE_APPROVERS` (main's `.factory/config.env`) and is not `AGENT_LOGIN`. An agent never posts one, and the guard blocks it from trying.
- It was posted after the latest push: after the newest workflow run of this pull request for the head commit (a time GitHub sets, not a commit's date). A new push, or a reopen, needs a new override.
- It was never edited. To change it, post a new one.
- It is a comment on the pull request's conversation. The text of a review does not count.

One override covers every stop of the spec review on that commit: the findings, the missing spec change, too large, could not run. It never covers `spec_ids` or `spec_match`: those are steps of the gate, and you fix them by changing files. The override used, with its author and reason, goes to the judge job's summary. `make report` counts the overrides on the pull requests merged that week ("Spec review overrides"), where `SPEC_RULES=on`.

**Check a green status before you merge.** Open the status link of a green `factory/spec-review` (Details). It must lead to a run of the `spec-review` workflow, and the pull request must not change `.github/workflows/spec-review.yml`.

### Limits

- **Edited workflow.** A pull request from this repository that edits `spec-review.yml` runs its own edited copy on its push, and that copy could post a false green. A comment on the pull request judges again from main's copy, and fails such a change until a person overrides it. More widely, anyone who can push an edited workflow to any branch can post any status with GitHub's token. So open the run link of a green status, as above.
- **Fork pull requests** are never read. A fork's own run cannot post a status; a comment on the pull request posts `failure` ("cannot review a fork PR: a person reviews it before merging"). An override cannot count for a fork, so the status stays red. A person reviews the change and decides whether to merge.
- **Two open pull requests from one branch** cannot be tied to one review. No override counts for either, and a comment on one makes the status fail ("cannot tie the review to this PR"). Close the twin.
- **Two pull requests from different branches at the same head commit** each post on that commit, with their own description and overrides. The one judged last sets the status.
- **`spec_match` runs only locally**, in the gate of a `make next` build (see `the-gate.md`, "The spec steps"). In CI the AI spec checker reads the spec change, but not word for word.

### The weekly drift check

The workflow `spec-drift` (`.github/workflows/spec-drift.yml`) catches what got past the review: an override, or a red pull request merged by hand. It runs every Monday at 04:23 UTC, or by hand, and only on the default branch, while `DRIFT_ENABLED` is `yes`. It uses the same three secrets.

- **`read`** reads main as it is, with no change. It asks the spec checker once per spec file, with that spec, the tests that name its points and the product files those tests import. It asks the docs checker once per docs file, with that doc and every spec file. A file that is too large gets the finding "could not check: too large". A file with a high or medium finding drifts. When the model cannot be asked, the job fails and nothing is published. With no spec file, nothing is asked.
- **`publish`** holds `issues: write` and no model secret. For each file that drifts it opens one issue labelled `from-drift`, or adds a comment to the open one. It opens at most 3 new issues a day (UTC); a file past the cap waits for the next run. It never sets `ready-for-factory` or any other label: a person reads the issue and decides.

## On this machine

When the checker model is one only your machine reaches (a local model, a server on your network or VPN, a company gateway, or a hosted provider whose key you keep on this machine), the spec review and the drift check run here instead of in CI. The steps, the scripts, the prompts and the status are the same as in CI; only the place differs.

### Turning it on

1. `SPEC_REVIEW_WHERE=machine` in `.factory/config.env` on main (the `local` profile sets it: `make models PROFILE=local`; with Frontier only or Hybrid, `./factory-setup --ai` asks where the review runs and writes it after your yes). A missing line means `ci`; `off` runs the review nowhere.
2. The CI switches must be unset, or both places would post: `gh variable delete SPEC_REVIEW_ENABLED` and `gh variable delete DRIFT_ENABLED`. Both commands below refuse while either is `yes` (also as an organisation variable). The CI secrets `CHECKER_MODEL_URL`, `CHECKER_MODEL_NAME` and `CHECKER_MODEL_KEY` are not needed.
3. The model's address and name in `.factory/local.env` (`CHECKER_MODEL_URL`, `CHECKER_MODEL_NAME`; see `.factory/local.env.example`), and its key, if it needs one, in `~/.config/factory/checker-key` (folder 700, file 600). The same address rule as in CI: `https://`, or `http://` to this machine or, with a warning, to a private address. With `MODEL_PROFILE=local` the checker should be a model you host: set-up offers none, and asks "Use it anyway?" (default no) before it uses one you type; and `make doctor` and `make models` warn when the address is not on this machine or a private address. A review over plain `http://` to a private address says `plain http` in its status.
4. Your login must be in `QUEUE_APPROVERS` on main, and not `AGENT_LOGIN`.

### The two commands

- `make spec-review PR=<n>` reviews pull request `n` into the default branch and posts `factory/spec-review` on its head commit. The description ends in `(run on <login>'s machine)` and the status links to the pull request. Run it again after a new push, or after an override comment: the review of a head is kept in `.factory/spec-review/<pr>-<sha>.json` (ignored by git, closed to the agent). A kept review is used only when main's judge, with no comment, fails it; then a second run on the same head applies the override with the judge alone and does not ask the model again. Any other kept review is not used, and the model is asked. An override counts only after the newest `pull_request` workflow run of the head (a time GitHub sets); with no such run the command says `no pull_request run for <sha>: override comments do not count`. When the head moved while it ran, the status stays on the commit it read, and the command says to run it again.
- `make drift` is the weekly drift check: it reads main as it is and opens or comments on `from-drift` issues, as the CI workflow does. The issues carry your login; issues opened by a login in `QUEUE_APPROVERS` (never `AGENT_LOGIN`) count as the check's own, for the comment and the daily cap.
- After a build session, `make next` runs the review itself when a pull request is open for the branch, always asking the model (it never uses a kept review). If it cannot, it prints `the review did not run: <reason>; retry: make spec-review PR=<n>`, and the build's result stands.

Both take the scripts, the prompts and every setting (`QUEUE_APPROVERS` too) from a copy of origin/main, never from the branch checked out here, and read the pull request's head in a worktree of its own, so a change in your working tree is never what they read. The model's settings go only into the environment of the step that reads the change: never on a command line, on the screen or in a file. When the model cannot be asked, nothing is posted, and the command prints the line to run again. Both refuse in an agent's shell, and the guard blocks them there, as it blocks an agent's own `gh api` write to a commit status.

For the weekly check, a line in your own crontab (`crontab -e`), every Monday at 04:23, in a checkout of main (the Models stage of `./factory-setup` prints it with this project's folder):

    23 4 * * 1  cd /path/to/project && make drift >> "$HOME/.cache/factory-drift.log" 2>&1

macOS has `crontab` too; the line was tried on Linux only.

### Trust

A status from CI cannot be changed by the pull request's code: GitHub runs main's workflow. A status from a machine is as trustworthy as that machine and the approver's login: an approver could post `success` by hand. That is the same trust as the approval itself, which is why only an approver may post it. Run the commands in a checkout of main that you trust: the scripts that do the work come from origin/main, but the command that starts them is the checkout's own. For a team that needs the stronger form, run the review in CI with a self-hosted runner next to the model (see `ci-runner.md`).

## Choosing the reviewer of `validate.sh ask`

`validate.sh ask <checker>` hands one checker to a reviewer outside your session. Codex uses it for all five checkers, since Codex has no read-only helper.

**Which reviewer answers.**

| Call | Reviewer |
|---|---|
| `ask <checker>` | The setup you build with: the builder `prepare` saved (`FACTORY_SETUP`, or this machine's record). With Codex, a new Codex session answers. |
| `ask <checker> --setup <key>` | The setup you name. Any setup with `reviews: true`. |
| `ask <checker>` for a checker on the `ask:` line | The `CHECKER_VENDOR` setup. Here the family rule stays: a setup of the builder's own family is refused (exit 2), with or without `--setup`. |

A reviewer of a different model family is stronger when you have one: models of one family tend to miss the same things. Use `--setup claude-code` (or another family) when it is installed and signed in. The default needs no second tool, so a Codex-only machine gets all five verdicts.

`ask` with no `--setup` exits 2 when the builder is not known (set `FACTORY_SETUP` and run `prepare` again) or cannot review (`reviews: false`, for example `codex-local`). Name a setup then.

**How the reviewer is kept apart.**

- It is a new session. It never sees your conversation, only the checker's prompt, the change, the spec and the rules file, in a throwaway copy of the tracked files (no `.git`, nothing git ignores). The copy is deleted after the run.
- It runs in its tool's read-only mode. Codex: `codex exec --sandbox read-only --ephemeral --ignore-user-config`. Your `~/.codex/config.toml` is not read, so only the model the setup names counts; no session file is kept.
- Before it asks, `ask` checks that the read-only mode works. Codex: `codex sandbox -P :read-only` runs twice in a throwaway folder. `true` must start, and `touch` must be refused and leave no file. No model is asked, so no tokens are spent. The probe reads your `~/.codex/config.toml`, while `codex exec` runs with `--ignore-user-config`: so the probe checks that the sandbox works on this machine, not the exact setup `exec` runs with.
- When that check fails (the sandbox does not start, or a write goes through), nothing is asked. The checker is saved as WARN, not valid, with the note "unanswered: the reviewer `<key>` (<tool>) could not start read-only: <reason>". `ask` exits 1, and the report shows the note.

Proof run, 2 December 2026, Codex 0.163.0: `codex exec --sandbox read-only` was asked to run `touch` and to write a file with its patch tool. Both were refused and no file was made.

## A checker from a different vendor

Off by default. **Recommended.** Models of one family tend to miss the same things, so the security checker is worth a second family. Set one line of `.factory/config.env`:

```
CHECKER_VENDOR=codex
```

The value is a setup key of `factory/ai-tools/setups.yaml` with `reviews: true`, of another model family than the tool you build with. `factory/routing.yaml` names the setting and the checkers it moves (`checker_vendor`: today the security checker). `make routes` shows the line in force.

**What changes.** `validate.sh prepare` takes `security` off the `run:` line and prints `ask: security by <key>`. `/validate` then runs `factory/scripts/validate.sh ask security`, which hands the question to that setup's reviewer driver, the same read-only driver `make cross-check` uses.

**What it sends, and where.** Exactly what `make cross-check` sends for that checker: the checker's prompt, the change and the spec, from a throwaway copy of the tracked files (no `.git`, nothing git ignores). They go to the second setup's tool and vendor. A project whose code may not leave the machine picks a setup whose `data_stays` fits, or keeps `CODE_MAY_LEAVE=no`, which refuses a hosted setup.

**Which model answers.** The tool's own default model; a local setup uses the `coding` role. `SECOND_REVIEWER_MODEL` belongs to `make cross-check` and is not read.

**It refuses (exit 2, one line naming the setting):**
- a value that is no setup;
- a setup that cannot review (`reviews: false`);
- a builder that is not known: set `FACTORY_SETUP`, or run `./install.sh --setup <key>` so the machine has a record. Without one, the builder could be of the vendor's own family;
- a setup of the builder's own family.

**A vendor that does not answer** (not signed in, not installed, no answer in time, no usable answer) is saved as WARN with the reason and is not valid. It is never a pass, and `validate.sh ask` exits 1.

**It is advice, not a merge gate** (rule R2), like every checker.

## A second reviewer

`/validate` is the first review: the checkers of the tool that built the change. A second reviewer is another tool, or another model, that reads the same change and answers the same five prompts. It is the step "now let another model look at it", as one command:

    make cross-check                  the finished change, with the five checkers
    make cross-check FILE=<path>      one document: a spec, a plan, any text file

It runs only when a person asks. It is never part of `make check`, and nothing starts it after `/validate`. No CI job runs it. It only reads. Advice only: its verdicts block nothing.

### Setting it up

One line in `.factory/config.env` names the reviewer by its setup key:

    SECOND_REVIEWER=codex

The setups that can review: `claude-code`, `qwen-code`, `claude-code-local`, `codex`.

| Setting | Meaning |
|---|---|
| `SECOND_REVIEWER` | The setup key. With no such line the command says how to set one, and stops |
| `SECOND_REVIEWER_MODEL` | Optional. For a hosted setup: another model of that tool. For a local setup: `coding` or `fast`, the role of the model. It is never the name of a local model: this file is committed |
| `SECOND_REVIEWER_SECONDS` | Optional. The time one question may take. Default 600 |
| `CODE_MAY_LEAVE=no` | Optional. For a project that keeps its code on its own machines: a reviewer on a hosted model is refused, with the reason, and nothing is sent |

The tool must be installed and signed in on your machine: `./install.sh --setup codex`, then `codex login`. The factory never asks for a key, never stores one and never prints one. The reviewer runs as you, with your own sign-in, as it does when you start it by hand.

### What it does, in order

1. It reads the settings. A reviewer that may not be used or is not installed stops here. So does Codex when it is not signed in. Claude Code and Qwen Code are not asked whether they are signed in: a run without a sign-in gets no usable answer and ends with 1.
2. It runs the gate (`make check`). When the gate fails, it stops. Nothing is sent and no tokens are spent. The secret scan is one step of the gate, so it has passed before anything goes to another provider.
3. It works out the change and finds the spec, by the same rules as `/validate`.
4. It asks the reviewer one checker after another. Each question starts the tool once, in its read-only mode, in a clean copy of the repository: the files git tracks, with no history, plus the change, the spec and the rules file. The copy is made once per run and deleted after it. The tool does not start in your repository. When the copy cannot be made, the run stops: nothing is sent and no tool is started.
5. It reads each answer by the same rules as the first review. A broken answer is asked for once more. After that the checker is recorded as "no usable answer". Nothing is guessed.
6. It writes the report and one `cross_check_result` event per checker: the setup key, the verdict and the counts. Never a prompt, an answer, the text of a finding or the name of a model.

### The report

The second review goes into the report of `/validate`, `.factory/reports/<task>-validate.md`, when `/validate` ran for this very change. Then the report has both reviewers in two columns, a list of where they differ, and a list of what both found. When `/validate` has not run, or ran for another change, the report holds the second reviewer alone and says so.

A second review that did not finish (you stopped it with Ctrl-C, or the run was killed) is marked as not finished where it is stored. The next report says in plain words, "This second review is not finished: it was stopped before every checker was asked. 2 of 4 checkers answered." (the number is how many checkers answered). A finished review reads as before. Run `make cross-check` again to get a whole one.

The top of the report says what kind of second opinion it was. One of three lines:

- Cross-check by a different model family.
- Second look by the same family, on another model. Models of one family tend to miss the same things.
- Second look by the same model in a fresh session.

Two findings count as the same when they come from the same checker and name the same file within three lines of each other. A leading `a/` or `b/` of a path, the mark of a diff, is ignored, so `a/src/x.py` and `src/x.py` are the same file. The limit: a real folder named `a` or `b` at the top of the repository is read as that mark too. Anything else is shown as raised by one reviewer. A finding that names a file that is neither in the repository nor in the change is marked.

When neither reviewer of the spec and security checkers is a frontier model, the report starts with this line, and nothing is blocked:

> This project keeps everything on your own machines. So the spec and security checks ran on your local model, not on a top frontier model.

A local setup has the family `local`. To tell the factory that your two local models come from different makers, name the families in `.factory/local.env` (`LOCAL_FAMILY`, `LOCAL_FAST_FAMILY`): a word you choose, never a model name.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | The review ran, whatever the verdicts are |
| 1 | It could not run: no reviewer set, the tool is missing or not signed in, the gate failed, the project may not send code out, or the reviewer gave no answer at all |
| 2 | A wrong argument or a broken setting |

`make` itself ends with 2 for both 1 and 2, and prints `Error 1` or `Error 2`. A script that needs the real code calls `factory/scripts/cross_check.py` through `uv run`, as the Makefile does.

### Reviewing a document

`make cross-check FILE=docs/specs/<file>.md` asks the reviewer six fixed questions about one document. The prompt is `factory/validators/document.md`.

| Question | What it looks for |
|---|---|
| Gaps | What a builder must know and the document does not say |
| Contradictions | Two places that say different things |
| Unclear wording | A sentence that can be read two ways |
| Not testable | An acceptance point with no way to be checked true or false |
| Scope | What is in the document and its own goal does not need |
| Trace | For a plan only: a step that goes back to no point of its spec |

- A document is a plan when a folder of its path is named `plans`, or its file name or first heading holds the word "plan". Its spec is the file it links, first on a line that starts with "Spec". With no link the report says "no spec found" and the other questions are still asked.
- Before anything is sent, the secret scan reads the document (and the spec, when it is sent too), and then every file of the clean copy: the reviewer can read those too, also a tracked file with a change you have not committed yet. A document that is a link is refused. With no scanner set, nothing is sent. The gate does not run: it is about code.
- Every finding must quote the document. A finding that quotes nothing, or words that are not there, is dropped, and the report says how many.
- The report is `.factory/reports/<document name>-review.md`. One reviewer: the tool that wrote the document has not reviewed it.
- The document is never changed.

### Limits

- The reviewer sees only the files git tracks. A file git ignores (`.env`, `.factory/local.env`, a build folder) and the history are not in the copy. It is told to judge only the change.
- The copy is not a wall. It decides where the tool starts, not what the tool may read: a tool that is told a path outside the copy may still read it. A change can hold a sentence that tells the reviewer to do so. Whether each tool's read-only mode stops that is not verified.
- With a hosted reviewer, any tracked file can leave your machine, not only the change: the tool may read every file in the copy. `CODE_MAY_LEAVE=no` refuses a hosted reviewer.
- The copy is made on every run. On a large repository that takes time and disk space; how much is not verified.
- In the copy, a tool reads the rules files it always reads (`AGENTS.md`). What that does to a review is not verified.
- The scorecard (`make eval-checkers REVIEWER=<key>`) gives the reviewer only the material of each case, not a copy.
- No winner. The report does not merge two verdicts and does not say who is right. A `FAIL` from either reviewer needs a fix or an override that a person records.
- A second reviewer of the same family tends to miss the same things as the first. The report says which kind it was.
- A change of more than 4000 lines is sent whole, with a note: a reviewer may not read all of it, and it will not say so.
- Run for real once (2026-10-09): Claude Code first and Codex second on one small sample change, Codex alone on a change of about 6000 lines (three usable answers in about 8 minutes; the spec checker was not asked, because no spec was found), one document, and the scorecard of Codex (84 runs in about 27 minutes, no unusable answer). One sample is not a measurement.
- Not verified: a local model as first reviewer with a frontier model second. Not verified: two local model families. Not verified: a second reviewer of the same family for real, what Codex answers when it is not signed in, the exact output of Qwen Code in its read-only mode, Claude Code through a gateway as a reviewer, and what any run costs.
- Two local model families reviewing each other: built, tested with stand-ins, not verified with two real families.
- The document review has no scorecard: there are no test documents with planted defects yet. How often it is right is not measured.

## Testing the checkers

### What it is

`factory/evals/checkers/cases/` holds 16 small changes to a made-up notes project. Twelve have one planted defect each: three per checker. Four are clean. Each checker prompt is run on the cases, and the script counts three things:

- **Caught**: on a defect case, the answer is valid, the verdict is not `PASS`, and at least one finding is left.
- **False alarm**: the same three things, on a clean case.
- **Invalid**: the answer broke the format, or there was no answer. An invalid answer is never "caught".

A defect case goes only to the checker of its kind. A clean case goes to all five. Each case is run 3 times, because a model does not answer the same way twice.

This is a smoke test on a few cases, not a measurement. With 6 runs per checker (9 for the architecture checker), one changed answer moves "caught" by 17 points (11).

### How to run it

    make eval-checkers

It needs a model. Name one in `.env` or in the shell, in one of two ways:

| Settings | What runs the cases |
|---|---|
| `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL`, and `LOCAL_LLM_API_KEY` if the server wants a key | The built-in runner: one call per row to an endpoint that speaks the OpenAI chat format |
| `EVAL_RUNNER_CMD` | Your own command. See "The runner contract" below |

`LOCAL_LLM_EXTRA_BODY` is optional: a JSON object whose fields are sent with every call of the built-in runner, for servers that need more settings. With `EVAL_RUNNER_CMD`, put the model's name in `EVAL_MODEL_LABEL` so the scorecard can say which model made it.

With no model set, the command says so and exits 0. That is not an error.

With the built-in runner the score is for **the prompt on that model**. It is not the score of the checker as it runs inside your AI tool, on the model of its level.

Options go in `EVAL_ARGS`:

| Option | Meaning |
|---|---|
| `--heldout` | Run the held-out cases instead |
| `--save-baseline` | Store this run as the baseline that later runs are compared with |
| `--prompts DIR` | Use the prompt files in another folder. The result is compared with the baseline but not saved |
| `--repeats N` | Run each case N times (default 3) |

For example: `make eval-checkers EVAL_ARGS="--heldout --save-baseline"`.

The command exits 0 whatever the scores are. It exits 2 only when the cases or the settings are broken, or the runner command failed.

### The runner contract

Anyone can write a runner. The command in `EVAL_RUNNER_CMD` is run with `sh -c` from the top of the repository, with two variables set:

- `EVAL_CASES`: the path of `cases.csv`. It has a header line and the columns `row_id`, `case`, `kind`, `checker`, `prompt`, `input`, `document`. `document` is `prompt`, an empty line, then `input`.
- `EVAL_ANSWERS`: the path the runner must write. One JSON object per line: `{"row_id": "...", "output": "..."}`, where `output` is the whole answer of the model.

A row with no line counts as invalid. Both files are in `.factory/eval/` and are not committed. The answer file is named for the set (`answers-tuning.jsonl`, `answers-heldout.jsonl`), so a run of one set never deletes the answers of the other. A runner may also write a side file next to it, with the same name and the ending `.models.jsonl`; the command deletes an old one before each run and reads it never.

### Through Claude Code

`make eval-checkers-claude` runs the same cases, but each checker runs as its Claude Code agent. The agent file asks for a model family (`opus` or `sonnet`). The scorecard files are the same four files; the field `model` says which runner made them, not which models answered.

A scorecard made this way belongs to the machine and the Claude Code settings it ran on. In our second run the test and architecture checkers were answered by the `sonnet` model alone. For the spec and security checkers the `opus` model answered on every row that has a model, and a second, stronger model answered together with it on 13 of 18 spec rows and 11 of 18 security rows of the tuning set. The cause is not verified. It may be a feature of the person's own Claude Code settings. So the spec and security scores are the scores of two models together on those rows, and another machine can give other numbers. The side file (below) shows which models worked on each row: read it before you compare two scorecards.

- It spends tokens (or a share of a subscription): one call per row (72 for the tuning cases, 12 for the held-out cases), and each call stops at 0.25 US dollars. It prints the tool's own cost estimate at the end. For every row it writes the full IDs of the models that worked on the call, with their token counts, to the side file `answers-<set>.models.jsonl` (no prompt and no answer text), and it prints a summary per checker.
- It needs a machine where Claude Code is signed in. CI never runs it.
- Each call runs as you: it has your sign-in to Claude Code and every variable of your shell. What narrows it is the agent's tool list (tools that read) and the empty folder it starts in.
- It tests the committed agent files. The option `--prompts` does not work with it: change the prompt, run `make ai-tools`, then run the tests.
- Each call runs in an empty temporary folder that holds only a copy of the agent files, so a checker does not see the expected answers, and no project hook runs. It is not locked in: the `Read` tool takes a full path, so a checker that knew where the answers are could read them. If an answer comes wrapped in a code fence, the runner removes the fence before the answer is scored.
- It stops after three calls in a row with no answer. Then try one call by hand:
  `claude -p "Check this change: +x = 1" --agent test-checker --output-format json`
- A score from this runner and a score from a local model are not comparable one to one: the model and the way of calling it both differ.

### The same cases through a second reviewer

    make eval-checkers REVIEWER=codex

It runs the same cases through the reviewer driver of that setup, with the message and the files of a real second review. So the score is for the reviewer as `make cross-check` uses it.

- These are real runs of that tool, on your own sign-in: 72 for the tuning cases, 12 for the held-out cases. It prints the number and asks `Run them? [y/n, Enter = n]`. What it costs is not known before the run. With no terminal it runs only with `EVAL_ARGS=--yes`.
- The result is a file of its own, `scorecard-<setup key>.json` (and `scorecard-<setup key>-heldout.json`), next to the first reviewer's. After the table it prints the stored scorecard of the first reviewer, so the two stand side by side.
- It is not compared with the baseline, and `--save-baseline` is refused: the baseline belongs to the first reviewer.
- Each row is asked once. A broken answer counts as invalid. A reviewer that has given no answer three times in a row from the start is stopped, with exit code 1.
- `CODE_MAY_LEAVE=no` does not stop it: the cases are made up, not your code.

### The EVAL Framework

The EVAL Framework is an optional, private tool. If you have it, the project owner gives you a runner command for `EVAL_RUNNER_CMD`. Everything here works without it.

### Baseline and warnings

Four files in `factory/evals/checkers/` are committed:

| File | Holds |
|---|---|
| `scorecard.json` | The last run of the tuning set: the scores, the runner, the model, the date (in UTC, so it can be one day behind your local date), and a fingerprint of each prompt file |
| `baseline.json` | The run of the tuning set that later runs are compared with |
| `scorecard-heldout.json`, `baseline-heldout.json` | The same for the held-out set |

When a run is worse than the baseline, the command prints a line that starts with `WARNING:`: fewer defects caught, more false alarms, or more invalid answers. On a pull request, the job `pr-notices` reads the committed scorecard and baseline and shows the same lines as warnings. It also shows a notice when a prompt file changed but the scorecard was not made again.

A warning never fails a check. The owner reads it and judges.

### Held-out cases

Four cases have `heldout: true`: one per defect kind. Never look at them, or at their results, while changing a prompt. Run them only on a prompt that is finished.

### Never a required check

No eval runs in CI, and the required workflow `factory-check` runs no model. `make eval-checkers` is not part of `make check`, and the job `pr-notices` is advice only. The only model calls in CI are those of the spec review and the weekly drift check, each off until you turn it on (see "The spec review in CI"). The test `test_the_required_workflow_never_runs_a_checker_or_an_eval` guards this: it fails if the required workflow or `make check` ever names a checker or an eval.

## The checkers in Claude Code

Type `/validate` in Claude Code, or `/validate docs/specs/<file>.md` to name the spec.

- The five checkers are agents: `spec-checker`, `security-checker`, `test-checker`, `architecture-checker`, `docs-checker`. Their files are in `.claude/agents/`. They are generated from `factory/validators/`; do not edit them.
- Each agent file lists only tools that read (`Read`, `Grep`, `Glob`), and no tool that changes a file or runs a command. The main session saves its answer and makes the fixes. `Read` and `Glob` worked inside an agent in a real `/validate` run (three `Glob` calls were logged with a good result, the first by the test checker). We never saw a `Grep` call: that `Grep` works inside an agent is not verified.
- The agent files of the spec and security checkers ask for `opus`; those of the test and architecture checkers ask for `sonnet`. The names are in `factory/validators/models.yaml`. They are family names: Claude Code picks the newest model of the family. In our runs a second, stronger model also answered on most spec and security rows; the cause is not verified (see "Through Claude Code").
- The main session saves each answer with the `Write` tool, and Claude Code asks a person for that permission. In a session with no person (`claude -p "/validate"`), the write is refused and the run stops before the report. Give the permission in advance with the rule `Edit(.factory/reports/**)` (a rule named `Write(...)` is not matched; Claude Code warns about it), for example: `claude -p "/validate" --allowedTools 'Edit(.factory/reports/**)'`. Do not widen this rule: it allows writes into `.factory/reports/` only, and the guard hook still judges every write and command. Even then, a compound shell command that runs `validate.sh` twice in one line is not covered by the skill's permission for single `validate.sh` calls, and the session runs them one by one.
- The skill's permission for `validate.sh` (`allowed-tools`) holds only for the turn in which the skill started. The checkers run as background agents, so the steps `collect` and `report` come in a later turn, where Claude Code would ask a person each time, and refuse in a `claude -p` run (issue #150). So the guard hook allows exactly these commands, after the guard said yes: `factory/scripts/validate.sh collect <checker>` for the five checkers, and `factory/scripts/validate.sh report`, each with an optional `--task <name>` before it. The call must name the top of the project as its folder. Any other word, a second command, `--file`, `--root`, `prepare` or `ask` gets no such answer and goes through Claude Code's own permission rules. While `FACTORY_GUARD_CONTROL=allow` is set, nothing is allowed this way: the agent may then have changed the script. A deny rule in your settings still wins. The code is `approve` in `factory/ai-tools/claude-code/cc_hook.py`.
- Because these steps run with no person, `validate.sh` never writes through a symbolic link, and never into a second name of another file (a hard link): each file is written new and then put in place. When the report file, the task folder, a checker's result or a folder above them is a link, or lies outside `.factory/reports/`, the step stops with exit 2, says which path, and writes nothing. Remove the link and run the step again.
- The checkers start at the same time (three calls in one message). A real run with three checkers took about one minute.
- To change a prompt or a model: edit the file in `factory/validators/`, then run `make ai-tools`, then run `make eval-checkers-claude` to test the checkers again.
