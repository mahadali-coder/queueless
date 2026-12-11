# Models at set-up, and the spec review and drift check on the person's machine: design

Date: 2026-11-13. Status: built (issue #365, milestone 1.0.8, step P9-S146); the address rule and the setting decided by the owner on 2026-11-13. See "Changes while building".
Target repository: `factory-starter` (v1.0.7 at the time of writing).
Marks used: **(owner)** decided by the owner; **(builder's call)** decided while writing, open to change; **(pending)** waits for the owner.

## Acceptance points

- [x] `factory-setup` has a stage "Models" in place of "AI tool": a mode (frontier only, hybrid, full local), then the harness, then only what that mode needs; the model that checks follows from the mode.
- [x] Three profiles in `factory/profiles/` hold each mode's model settings; set-up writes the chosen one into `.factory/config.env`, and the new make target `models` shows and switches it.
- [x] `make next` uses the router: the spec step at the `spec-check` level, the build on `NEXT_MODEL` (else the T4 model), and it prints the model it starts.
- [x] On this machine, the checker model's address and name are in `.factory/local.env` (ignored by git) and its key in `~/.config/factory/checker-key` (folder 700, file 600), never in GitHub secrets, on a command line or on the screen.
- [ ] Every setting this adds is in the starter's own files with a comment: `SPEC_REVIEW_WHERE`, `NEXT_MODEL` and `MODEL_PROFILE` in `.factory/config.env`, `NEXT_MODEL` in `.factory/local.env.example`, `CHECKER_MODEL_URL` and `CHECKER_MODEL_NAME` in `.factory/local.env.example`, and the settings table of `docs/guides/the-gate.md`; a test fails when code reads or setup writes a setting those files do not name. (Built: the test `factory/tests/test_settings_named.py`; open until the owner adds the three lines to `.factory/config.env`.)
- [x] Any OpenAI-style endpoint the machine reaches works: a local server, a LAN or VPN server, a company gateway, OpenAI, OpenRouter. Setup checks it with one small call before it saves. (Built with stand-ins; the real runs that "Tests" names, against a local model and OpenRouter, are still to do.)
- [x] After a build session opens a pull request, `make next` reviews it and posts `factory/spec-review`, marked as a run on this machine.
- [x] The new make target `spec-review PR=<n>` reviews a pull request again, and applies an override comment.
- [x] The new make target `drift` runs the weekly drift check on this machine.
- [x] Neither command runs in an agent's shell; only a login in `QUEUE_APPROVERS` posts the status.

## Why

The spec review (`spec-review.yml`) and the drift check (`spec-drift.yml`) run only in GitHub Actions, with the model in GitHub secrets. Many projects use a model only the person's machine can reach: a local model, a server on the LAN or behind a VPN, a company gateway, or a hosted provider (OpenAI, OpenRouter) whose key the person keeps on that machine **(owner: "any model that machine can access", "even model in openai, openrouter")**. GitHub's runners reach none of the first three, and not every project has a self-hosted runner next to its model. Those projects get no spec review today.

## Goals and non-goals

- One review, two places to run it. The same code (`spec_review_read.py`, `spec_review_judge.py`), prompts and settings, and the same status `factory/spec-review` and override comment.
- Not a replacement for CI: for a team, the CI review with a self-hosted runner next to the model stays the advice (see "Trust").
- Not in scope: other API formats than the OpenAI chat format; a model per checker.

## How it works

### Where it runs: one setting

`.factory/config.env` gets `SPEC_REVIEW_WHERE=ci|machine|off` **(owner, 2026-11-13)**, with a comment, in the starter's own file **(owner: "make sure the setting for starter factory contain any new thing we add")**. It is a control file: an agent cannot change it. `ci` is today's behaviour (`SPEC_REVIEW_ENABLED` and `DRIFT_ENABLED` are `yes`, model in secrets). `machine` leaves both variables unset, so the CI workflows do nothing, and the CI judge never answers an override comment with "no review". `off` is neither.

### The model's settings

`.factory/local.env` (already ignored, already read by `make next`) holds `CHECKER_MODEL_URL` and `CHECKER_MODEL_NAME`, the same names as the CI secrets; `.factory/local.env.example` names them with a comment. The key is never in `local.env` (its own rule: "Never put a key here"): it is in `~/.config/factory/checker-key`, folder 700 and file 600, as the agent's token is (`agent-identity`) **(builder's call)**. `checker_model.py` reads the three from there when no environment variable is set. Setup asks:

1. Which model: OpenAI (`https://api.openai.com/v1`), OpenRouter (`https://openrouter.ai/api/v1`), or another address (full local: only another address, see "Changes in 1.0.9").
2. The model's name.
3. The key, read without echo, written to `~/.config/factory/checker-key`. A key is optional for a server that wants none.
4. One call with a short prompt; on failure it says what the server answered (never the key) and asks again.

### `make next` posts the status

After a build session, when a pull request is open for the branch, `make next` (in the person's own terminal) runs:

1. `spec_review_read.py` on base...head, from a copy of origin/main's `factory/` (`git archive` of origin/main into a temporary folder), so the branch cannot change the review's code, prompts or settings.
2. `spec_review_judge.py` with the PR's comments, from the same copy.
3. `gh api` to post `factory/spec-review`, with the description ending in "(run on <login>'s machine)" and `target_url` the pull request.

A failure to reach the model posts nothing and says how to retry: the new make target `spec-review PR=<n>`.

### New make target: `spec-review PR=<n>`

The same three steps for any pull request into the default branch, for new pushes or a pull request not made by `make next`. With `--judge-only` behaviour when the head was already reviewed: an override comment is applied without asking the model again (the review is kept in `.factory/spec-review/<pr>-<sha>.json`, ignored by git).

### New make target: `drift`

`spec_review_read.py --whole-main` and `drift_publish.py` from origin/main's copy, issues labelled `from-drift` as today. Weekly by hand, or a cron line the guide gives.

### Guards

- Both commands refuse when `CLAUDECODE` is set, as `make next` does, and the guard blocks them in an agent's shell.
- The guard already blocks an agent from posting a commit status; a test pins `factory/spec-review` there.
- The poster must be in `QUEUE_APPROVERS`; else the command stops.
- The status is posted on the head sha the review read; a newer push needs a new review.

## Trust

A status from CI cannot be changed by the pull request's code: GitHub runs main's workflow. A status from a machine is as trustworthy as that machine and the approver's login: an approver could post `success` by hand. That is the same trust as the approval itself, which is why only an approver may post it. The guide says so, and names CI with a self-hosted runner for teams that need the stronger form.

## The address rule

`https://` to any address. Plain `http://` to this machine (`127.0.0.1`, `localhost`, `[::1]`) and also to private addresses (10/8, 172.16/12, 192.168/16, fd00::/8) **(owner, 2026-11-13: option B)**. With a private `http://` address, setup prints a warning line (the key and the code cross the network unencrypted) and each review's note says so. A public address on `http://` is still refused. The same rule for the CI secrets, `checker_model.py` and `spec_review_step.py`. A host name is checked by what it resolves to, at each call **(builder's call)**.

## The models at first set-up

The owner asked why the first set-up has no model step. Today the "AI tool" stage only prints a note (Claude Code, the default; other tools with `./install.sh --setup <key>`): the AI menu was left for later in the set-up design (#292, item 1, about 2 days). The model that builds and the model that checks are two different settings, and set-up asks only the second (#360).

One stage "Models" in place of "AI tool", in 1.0.8 **(owner, 2026-11-13)**. It asks a mode first, then the harness, and only what that mode needs **(owner: "user can choose simple mode: frontier only/hybrid/full local -> harness")**. Today `make next` starts `claude` with no model, so each person's own Claude Code default builds (in the T13 trial: `fable`, from `~/.claude/settings.json`): nobody chose it and nothing showed it.

### The stage

```
── Models ──
  How do AI models work in this project?
    1. Frontier only: hosted models (Claude, GPT); the code goes to the model's host
    2. Hybrid: a frontier model plans and reviews, a model you host builds
    3. Full local: only models you host; the code stays on your machines
  Number [1]:

  The harness (the AI tool):
    1. Claude Code (recommended)
    ...
```

| | Frontier only | Hybrid | Full local |
|---|---|---|---|
| Harness choices | `claude-code`, `codex`, `opencode-frontier` | `claude-code`, building handed to `qwen-code` | `qwen-code`, `claude-code-local`, `opencode`, `codex-local` |
| The model that builds | The profile's `NEXT_MODEL` (empty: the T4 model); set-up checks the sign-in (`claude` then `/login`) | Frontier plans; the hosted model's address and names into `.factory/local.env` | The hosted model's address and names into `.factory/local.env` |
| The model that checks | A hosted key; the review in CI | A hosted key; the review in CI | The hosted model; the review on this machine (in CI only with a self-hosted runner) |
| Questions | about 3 | about 5 | about 5 |

The checker follows from the mode, so it is a confirmation (Enter), not a new subject. A harness that is not installed is installed with `./install.sh --setup <key>` after a yes.

### Profiles

Three files, `factory/profiles/frontier.env`, `hybrid.env` and `local.env`, each the whole set of model settings of its mode: the `ROUTE_` lines (levels, caps, effort), `ROUTE_OPEN_WEIGHT`, `NEXT_MODEL` and `SPEC_REVIEW_WHERE`, each line with a comment. The mode question chooses one; set-up writes its lines into `.factory/config.env` and records `MODEL_PROFILE=frontier|hybrid|local` there.

| Setting | frontier | hybrid | local |
|---|---|---|---|
| `ROUTE_T1_ROLE`, `ROUTE_T2_ROLE` | `fast`, `coding` (no local model: the fallback model, as today) | `fast`, `coding` | `fast`, `coding` |
| `ROUTE_T3_MODEL`, `ROUTE_T4_MODEL` | `sonnet`, `opus` | `sonnet`, `opus` | `coding`, `coding` (effort `off`) |
| `ROUTE_FALLBACK_MODEL` | `haiku` | `haiku` | `none` |
| `ROUTE_OPEN_WEIGHT` | `no` | `no` | `yes` |
| `NEXT_MODEL` | empty (the T4 model) | `coding` | `coding` |
| `SPEC_REVIEW_WHERE` | `ci` | `ci` | `machine` |

The values are the builder's call, checked against the scorecard in `choosing-a-setup.md` when built. In the `local` profile every level runs on a model you host: the checkers run on the local model through `ROUTE_OPEN_WEIGHT=yes` (T2), T3 and T4 name the local `coding` role, there is no fallback (`none`), and `make next` builds on the local `coding` role. Nothing in it sends code to a hosted model.

### Detail stays in the two files a person can read

- `factory/routing.yaml`: which kind of job runs at which level (as today; `make check` compares it with the scorecard).
- The `ROUTE_` lines and `NEXT_MODEL` in `.factory/config.env`: which model each level uses. A person changes a line; the profile is only where the lines started.
- `.factory/local.env` may set `NEXT_MODEL` for one machine; it wins over `config.env`, and `make next` says so.
- The new make target `models` prints the profile, the table in force (as `make routes`), and each line that differs from the profile. `models PROFILE=<name>` lists every line it would change and writes them only after a yes; it refuses in an agent's shell, as `config.env` is a control file.

### `make next` uses the router

- The spec step runs at the `spec-check` level (T4: `opus` in the frontier profile).
- The build step runs on `NEXT_MODEL`, or the T4 model when it is empty.
- `make next` passes the model to Claude Code (`claude --model <model>`; a local role through the gateway) and prints it first: `model: opus (T4, profile frontier)`, or `model: fable (NEXT_MODEL in .factory/local.env)`.

The rest of #292 item 1 (billing and limits, a second reviewer, `CODE_MAY_LEAVE`) stays in #292.

## Tests

Stand-ins for the model and `gh`: setup's three choices; the key never on a command line, the screen or the log; the status posted with the marker; an override applied; refused in an agent's shell and for a login not in `QUEUE_APPROVERS`; origin/main's copy used, not the branch's. One real run against a local model and one against OpenRouter in a trial project.

## Changes while building

Rulings made while building (#365, step P9-S146), which change the text above where they differ:

- Full local is really local **(owner, 2026-11-16)**: `ROUTE_T3_MODEL` and `ROUTE_T4_MODEL` take a local role (`coding`, `fast`) as well as an alias, and a level on a role runs on the local model as T1 and T2 do (no cap, the local effort words). `ROUTE_FALLBACK_MODEL` takes `none`: a local model that does not answer fails the attempt, with no hosted run. The `local` profile sets T3 and T4 to `coding` (effort `off`), the fallback to `none`, `ROUTE_OPEN_WEIGHT=yes` and `NEXT_MODEL=coding`.
- The hybrid profile has `NEXT_MODEL=coding`: the mode's own text ("a model you host builds") wins over the table's first "empty".
- `make next` always starts Claude Code, whichever harness the Models stage installed. A local role (`coding`, `fast`) runs Claude Code through the factory gateway (`make gateway`). When no `ROUTE_` line is in `.factory/config.env` (a project from before the router), `make next` starts Claude Code on its own default model and says so.
- With no `pull_request` workflow run tied to the head commit, override comments do not count: an override counts only after that run's time, which GitHub sets.
- A kept review (`.factory/spec-review/<pr>-<sha>.json`) is used only to apply an override to a review that failed; any other run asks the model again. After a build, `make next` always asks the model.
- The drift check on this machine counts as its own the issues opened by the bot and by the logins in `QUEUE_APPROVERS` (never `AGENT_LOGIN`), for the comment and the daily cap.
- A new guard rule: an agent's `gh api` write to a commit status (`statuses/`), `factory/spec-review` or any other, is blocked. Reading statuses passes.

## Changes in 1.0.9 (issue #371)

- Full local keeps the checker local: the Models stage offers only an address the person gives (Enter: the model they host), no OpenAI or OpenRouter. When the address typed is not on this machine or a private address it says so and asks "Use it anyway?" (default no); a no asks the address again. With `MODEL_PROFILE=local`, `make doctor` and `make models` print one warning line (advice only) when `CHECKER_MODEL_URL` is not on this machine or a private address, or does not resolve: a checker set to a hosted address by the 1.0.8 set-up is said, not silently kept. The test is the address rule's own (`checker_model._kind`), applied to `https://` too.
- Frontier only and Hybrid ask where the spec review runs: in CI (the default), on this machine, or nowhere. On this machine asks the checker model (OpenAI, OpenRouter or another address) and writes `SPEC_REVIEW_WHERE=machine` only with the profile's lines, after the yes to "Write them?"; the CI switches are refused while on, as for full local. A later `./factory-setup --ai` offers the answer given before.
- When the review runs on this machine, the Models stage prints the crontab line for the weekly `make drift`, with the project's folder.
- The summary of a new project says, on the "Fill in" line, that the specs in `docs/specs/` came from the starter and `make specs-init` writes the project's own. To keep the worst real summary of each mode to one screen (25 lines, 28 in full local; each line at most 120 characters): the runner and the CI review left off share one line ("Not used yet: ..."), the Models line says when the CI review is on, a self-hosted runner joins the first-commit line, the board token's date joins the board line, the personal account's board line joins the labels line, and the Next block names the sign-in on the `make doctor` line and keeps `make gateway` as a command only (the Models stage said both).
- The routing advice: when the level above runs the same local role (full local T3 and T4 both `coding`), "move it up one level" changes nothing, so the line names the effort setting or a stronger model for the role (`LOCAL_CODING_MODEL` in `.factory/local.env`).

## Changes in 1.0.10 (issue #383)

- `make next` starts the person's AI tool, no longer always Claude Code: `AI_TOOL` in `.factory/local.env` (`claude-code`, `codex`, `qwen`, `opencode`), written by the Models stage from the harness (Hybrid: `claude-code`, its frontier model plans through Claude Code). Without it, the machine record decides (Claude Code when a recorded setup runs it, else the last setup's tool), else Claude Code. A tool other than Claude Code goes through `factory/scripts/as_agent.sh` when `AGENT_LOGIN` is set; it takes a `NEXT_MODEL` that is no Claude Code name where it can (Codex, Qwen Code), Codex reaches a local role through `CODEX_PROFILE`, and otherwise one line says the model line is not applied. The gateway line and `make gateway` in the summary are for Claude Code only.
- The Models stage asks the sign-in of that tool in its own words (Codex `codex login`, Qwen Code `qwen` then `/auth`, OpenCode `opencode auth login`), only in Frontier only and Hybrid, as before; the summary's reminder follows. `make doctor` and the machine stage check that tool as well as the recorded setups'.
