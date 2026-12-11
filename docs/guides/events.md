# Events

## What this is

Every part of the factory that does something worth counting writes one line to a log. The log is how we get numbers later: what a task cost, how long it took, how often a person had to step in.

The log is one file per project: `.factory/log/events.jsonl`. It is not in Git. Each line is one JSON object. The format lives in one place, `factory/scripts/events.py`. Tests check this guide against that file.

## The common fields

Every line has these seven fields.

| Field | What it holds |
|---|---|
| `ts` | The time, in UTC, like `2026-10-14T10:00:00Z` |
| `event` | The kind, from the table below |
| `task_id` | The task, from `FACTORY_TASK_ID` or the branch name |
| `run_id` | The run, from `FACTORY_RUN_ID` |
| `session_id` | The AI session, from `FACTORY_SESSION_ID` |
| `actor` | A role, never a name: `agent`, `ci` or `person`, from `FACTORY_ACTOR` (`ci` in CI) |
| `data` | The keys of the kind, as in the table below |

A line may also have `reason`. It is a short sentence. See the third rule.

The `actor` says what kind of writer it was, never who: the AI tool hooks give `agent`, CI gives `ci`, and a command a person runs (`make event`, `make pr-events`) gives `person`. A `FACTORY_ACTOR` that is not one of the three is not written: `actor` is then `null`, with a reason.

## The kinds

A line may leave out a key of its kind. It may not hold a key that its kind does not list. A value has one type: a number, a flag (true or false), a label (a string of at most 200 characters), or counts (a mapping of labels to numbers, flags, labels or further mappings).

| Kind | Written by | Keys |
|---|---|---|
| `run_started` | the AI tool hooks | `resumed` |
| `run_finished` | the AI tool hooks | `end_reason`, `gate`, `prompts` |
| `check_step` | `check.sh` (result `pass`, `fail`, `skipped`, or `not_run` for a step that had nothing to judge with, such as `routing` with no scorecard, or a gate part the change did not touch; a part's step is `<step>:<part>`, such as `test:web`, see `the-gate.md`, "Gate parts"); the Stop hook of a `make job` local session (mode `stop`, step `gate`, result `skipped`, no duration, with a reason) | `mode`, `step`, `result`, `duration_ms`, `gate_id`, `stage`, `cpu_ms` |
| `validate_result` | `validate.sh report` | `gate`, `spec_found`, `checkers` |
| `cross_check_result` | `cross-check.sh` | `kind`, `setup`, `checker`, `verdict`, `high`, `medium`, `low`, `dropped`, `valid`, `tries` |
| `model_usage` | the usage collector | `model`, `calls`, `input_tokens`, `output_tokens`, `cache_write_tokens`, `cache_read_tokens`, `cost_usd`, `estimate`, `prices_of` |
| `route_decision` | `make job`, once per attempt | `kind`, `mark`, `level`, `model` (the role or the alias, never a model's ID; `no answer` when the local model gave no output), `fallback`, `attempt`, `result`, `seconds`, `input_tokens`, `output_tokens`, `effort` (the word asked for, or the word default when the line is empty; for a local level this is the word before the role's `LOCAL_EFFORT_` map in `.factory/local.env`, not the word sent to the model) |
| `human_interaction` | the AI tool hooks | `count` |
| `pr_opened` | `make pr-events` | `pr`, `at`, `by_agent` |
| `pr_first_review` | `make pr-events` | `pr`, `at`, `by_agent` |
| `pr_merged` | `make pr-events` | `pr`, `at`, `by_agent` |
| `deployed` | nobody yet (there is no deployer yet) | `pr`, `at` |
| `incident_linked` | a person, `make event` | `pr`, `cause_pr` |
| `reverted` | a person, `make event` | `pr` |
| `budget_refused` | the prompt hook | `period`, `spent_usd`, `limit_usd` |

## The three rules

1. Files are only ever added to. A writer adds a line at the end. Nothing rewrites or removes a line.
2. A later fact is a new event, never an edit of an old line.
3. A value that cannot be known is `null` with a `reason`, never zero. A zero says "we counted and found none". A `null` says "we do not know".

The same goes for the IDs and the actor. If `task_id` is `null`, the line has a `reason`, and the reason names it.

One step takes lines out of the local log: `make logs-archive`, once they are in the archive and were read back. The data rules ask for it. See "The archive" below.

## What never goes into a line

A line holds IDs, counts, times, results and labels. It never holds:

- secret data
- personal data
- the text of a user's message, or of a model's answer
- the full text of a prompt

The longer rules are in `docs/guides/data-rules.md`.

## A writer never fails what it is part of

`write_event` never raises. If the log cannot be written, the check or the hook goes on. It also refuses to write through a link, and it adds each line with one write, so lines from many processes do not mix.

## How to read the log

`read_events` gives the lines that are JSON objects, in order, and the number it skipped. A half line, text that is not JSON and bad bytes are skipped, and counted. `problems` says in plain words what is wrong with one line. It checks the fields, the kind, the keys, the types, the length of a label and the `reason`.

## A run: start, end and a person stepping in

A run is one AI session. The hooks of the AI tool write three kinds about it.

- `run_started`: the session starts. The start hook makes the `run_id`: twelve hex characters, kept in `.factory/log/run-<session>`. A session that is resumed keeps its `run_id`, and the line says `resumed: true`.
- `human_interaction`: a person sent a prompt. The first prompt starts the work and is not counted. From the second prompt on, each one writes a line, and `count` is the number of prompts after the first. Only the number is kept. The prompt hook looks only at whether the prompt starts with the tool's own notice tag, and keeps nothing of it: when a helper agent that ran in the background ends, Claude Code sends a notice that starts with `<task-notification>` as a new turn. No person sent it, so it is not counted (seen in 2.1.299).
- `run_finished`: the session ends. `end_reason` is the tool's own word for why. A headless Claude Code run (`claude -p`) gives `other`. A reason that is not a short label is `null`, with a reason. `gate` is the result of the last full gate of this session: `fail` if one step of it failed, else `pass`. With no full gate in the session, it is `null` with a reason. `prompts` is the number of prompts in the session so far.

The `task_id` is `FACTORY_TASK_ID`, or else the branch name. On `main` it is `null`, with a reason. The hooks give all three IDs to the gate they start, so its `check_step` lines carry the same `task_id`, `run_id` and `session_id`.

A gate or a checker that is not started by a hook (`/validate`, `make check`, `make cross-check`) still takes the task from the branch. The run and the session come only from the AI tool:

- Claude Code: the start hook writes `FACTORY_RUN_ID`, `FACTORY_SESSION_ID` and `FACTORY_ACTOR=agent` to the file in `CLAUDE_ENV_FILE`, and Claude Code applies that file to each later shell command of the session. So a `/validate` or a `make check` that the agent runs carries the run and the session. Seen in a new headless session (`claude -p`) of version 2.1.299. A resumed session was not tried: the start hook runs again then and writes the lines again. The task is not written there: the agent may change branch.
- A person who runs `/validate` or `make check` in a shell of their own, and the agent of another AI tool: the line carries the task but not the run or the session (`null`, with a reason), and `actor` is `null`.

Some things to know:

- Claude Code ends a session each time `claude -p` returns, also when the session is resumed later. So a resumed session has one `run_finished` for each time it ran, all with the same `run_id`. The last one is the end of the run.
- By Claude Code's documentation, the start hook also fires after a compaction. If the session keeps its ID then, that line also says `resumed: true`. Not verified.
- A session that ends without the start hook (for example, a hook that was added in the middle of it) has `run_id` `null`, with a reason.
- If the log cannot be written, the hook still exits 0. A record that cannot be kept never stops the session.

## What a run's models used, and an estimated cost

When a Claude Code session ends, the end hook writes `model_usage` lines first, one per model, then `run_finished`. The usage collector is `factory/scripts/usage.py`.

Where the numbers come from: Claude Code gives the end hook the path of the session's record file (`transcript_path`). Each answer of a model is a line there, with the full model ID and its token counts. Helper agents of the session (the Agent tool) write their own record files next to it, in `<session>/subagents/`, and the collector reads those too. Of each line, it reads the model and the counts of an answer, nothing else: no prompt, no answer, no thinking, no tool call. It needs no listening program, no port and no new tool.

What the keys hold:

- `model`: the full model ID, like `claude-sonnet-5-5`.
- `calls`: the number of answers. One answer can take several lines of the record; it counts once.
- `input_tokens`, `output_tokens`, `cache_write_tokens`, `cache_read_tokens`: the sums of the counts of those answers.
- `cost_usd`: an estimate in US dollars, rounded to four places: the counts times the prices in `factory/ai-tools/prices.yaml`.
- `estimate`: always `true`.
- `prices_of`: the day the prices were read from the provider's page.

On version 2.1.299, the sums were the same as the tool's own report, and the cost from the price page was the same as the tool's own cost. This was shown for sessions of one model (Claude Haiku 5.5), with and without a helper agent; other models were not tried.

What the cost is: an estimate from the token counts and a dated price list. It is not the bill: it does not know a discount, a plan with a monthly fee, a tax, or a price that changed after `prices_of`. A cost below half a hundredth of a cent shows as 0.0 after rounding. Claude Haiku 5.5 costs more for prompts over 100,000 tokens; the file holds the lower price, so a session with such prompts costs more than the estimate.

What is unknown is `null`, with a reason, never 0:

- No record path, a record that cannot be read, or one with more than 200 MB to read: one line with `model` and every count `null`.
- A model that is not in the price file: its counts, and `cost_usd` and `prices_of` `null`.
- A count that one answer of a model does not give: that sum is `null`, and so is the cost.
- Cache writes for which the record does not say which were kept for an hour (those cost more): `cost_usd` is `null`. The counts are still there.

A resumed session: Claude Code ends a session each time `claude -p` returns, and the record file grows. So the collector keeps, per session, where it stopped in each record file: `.factory/log/usage-<session>`. Each end adds a line there (the byte and the file name) and counts only the answers after it. So the `model_usage` lines of a run add up to what the run used: sum them per `run_id` and `model`. An end with no new answers writes no `model_usage` line.

To update the prices: open the page named in `factory/ai-tools/prices.yaml`, copy the figures per million tokens of each model (input, output, 5-minute cache writes, 1-hour cache writes, cache hits), and set `read_on` to that day. A new model needs its full ID as the record writes it. Lines already in the log keep their old estimate; a new price never rewrites them.

Which tools give no usage: OpenCode and Codex have no end hook here, so their runs have no `model_usage` line. Qwen Code's work is counted as in the next section.

## The work of local models

A local model's `model_usage` line names the role, never the model: `model` is `coding` or `fast`. Where the numbers come from:

- A job of the router (`make job`) on a local level: after each attempt on a local role, `factory/scripts/routing.py` writes one line from the token counts in Qwen Code's JSON output (the `usage` of its `result` event), the same counts as in the attempt's `route_decision`. An attempt that gave no counts writes no line. A fallback to the small frontier model writes no local line.
- A Qwen Code run started by hand (`qwen -p ... -o json`): no hook of Qwen Code 0.25.0 sees the session's counts (a probe found that `SessionEnd` does not fire in a headless run, and `Stop` gets only the size of the last prompt). So a person saves the JSON output and adds its line:

      qwen -p "..." -o json --yolo > out.json
      make usage-local ROLE=coding FILE=out.json

  `ROLE` is `coding` or `fast`, the role whose model ran. Any other role, or a file that cannot be read, is refused with one line. A file with no counts writes nothing and says so.

What the keys hold: `calls` 1 (one session), `input_tokens` and `output_tokens` from the tool, `cost_usd` 0, `estimate` `false`, `prices_of` `local`. Cost 0 means no API price, not that the work was free: the machine that runs the models has its cost, and that cost belongs in the infrastructure cost line (`local_model_hours` and `hosting_usd` in `INFRA_COSTS_FILE`, see "The cost section"). The cost figures of the report leave local lines out, so they do not change a cost, and the report's "Share of work by local models" counts them.

The two shares count differently. "Share of work by model" counts all four token kinds (input, output, cache write, cache read), while "Share of work by local models" counts input plus output only, because a local line gives no cache counts.

What is not counted:

- A Qwen Code run by hand whose output was not passed to `make usage-local`: it has no line.
- Local cache-read tokens: Qwen Code's output gives `cache_read_input_tokens`, but the local line keeps only input and output.
- OpenCode and Codex runs: they write no `model_usage` line at all.
- Nothing stops the same file being added twice: each `make usage-local` writes a new line, so the same run is then counted twice.

## Events from the code host and from a person

`make pr-events` asks the code host with `gh` for the pull requests and adds `pr_opened`, `pr_first_review` and `pr_merged` for those that are not in the log yet. Run it twice and the second run adds nothing. When `LOG_ARCHIVE_DIR` is set, it also reads the pull request lines of the archive, so a pull request whose lines `make logs-archive` took out of the local log is not added again. (For the report: count these events by `data.at`, and count each pair of kind and `pr` once.) A person runs it, and `make report` runs it first. No CI job writes these events. `SINCE=<YYYY-MM-DD>` limits it to newer pull requests (`make pr-events SINCE=2026-09-01`).

- `at` is the time the code host gives: when the pull request was opened, when the first review came, when it was merged. The first review is the earliest one that is not by the author. A pull request with no such review has no `pr_first_review`.
- `by_agent` is `true` when a commit of the pull request has a `Co-Authored-By:` line that names an AI tool (Claude, Codex, Qwen, OpenCode). It is `false` when no commit has one. It is `null`, with a reason, when the commits could not be read; such a line stays `null`, as the next run adds nothing for a kind that is there. The list of names is `AI_TOOLS` in `factory/scripts/pr_events.py`.
- The `task_id` is the branch name of the pull request. A pull request with no branch name, or from `main`, has `task_id` `null`, with a reason; never the branch the person is on.
- Nothing from the pull request is kept except numbers, times and flags: no title, no text, no commit message, no name of a person.
- Without `gh`, or without an answer, it prints one line and exits 0. It is advice.

`incident_linked` and `reverted` are written by a person, after the fact. A late event is a new last line (rule 2); the old lines stay as they are.

    make event KIND=incident_linked PR=12 CAUSE=9
    make event KIND=incident_linked PR=12 CAUSE=unknown
    make event KIND=reverted PR=12

`PR` is the pull request that had the incident or was reverted. The line carries the task of that pull request: the `task_id` of its `pr_opened` line (in the log, or in the archive), else its branch as `gh pr view` gives it, else `null` with the reason "The task of pull request 12 is not known." Never the branch, the run or the session of whoever runs the command. `CAUSE` is the pull request that caused the incident. With `CAUSE=unknown`, `cause_pr` is `null` with a reason. The `actor` is `person`, or `FACTORY_ACTOR` when that is one of the three roles (`agent`, `ci`, `person`). The git user name is not read. Any other kind is refused with one line. A later agent can call the same script (`factory/scripts/events.py add`).

`deployed` is not written yet: there is no deployer. The format names it so that the report can already count on it.

## Which tool writes what

| Tool | `run_started` | `human_interaction` | `run_finished` | `model_usage` | `check_step` |
|---|---|---|---|---|---|
| Claude Code | yes, start hook | yes, prompt hook | yes, session end hook | yes, session end hook | yes, from the gate its hooks run |
| Qwen Code | yes, start hook | no | no | a router job: yes, `routing.py`; a run by hand: `make usage-local` | yes, from the gate its hooks run |
| OpenCode | no | no | no | no | yes, from `make check` only |
| Codex | no | no | no | no | yes, from `make check` only |

Claude Code: the six hooks are in `.claude/settings.json`, written by `make ai-tools` (see `ai-tool-setup.md`). The prompt hook and the session end hook were seen to fire in a headless run (`claude -p`) of version 2.1.299, also in a resumed one, and a resumed session kept its session ID.

Qwen Code: its pinned version (0.25.0) lists both hook events in its documentation. But there, the prompt event also fires on tool results and on hook sends, not only when a person types, so it would count more than a person did. No real Qwen Code run tried them: the machine where this was built has no local model server set up for it. Not verified, so: Qwen Code gets the start hook only, and its runs carry no `human_interaction` and no `run_finished`.

OpenCode and Codex have the guard only. Their runs write `check_step` lines and nothing else of a run.

To switch the run events off for Claude Code, take the `UserPromptSubmit` and `SessionEnd` hooks out of `HOOKS` in `factory/ai-tools/claude-code/cc_generate.py`, then run `make ai-tools`. The start hook stays: the stop loop needs it.

## The gate run, `gate_id`

Each run of `check.sh` makes a `gate_id` (twelve hex characters) and writes it on every `check_step` line of that run. A run is one call: `--full`, `--commit`, or one `--edit` of a file. In CI the job sets `FACTORY_GATE_RUN` (the workflow run ID and attempt); when it is set and is 1 to 40 letters, digits or `-`, it is the `gate_id`, so the changed and the complete stage of one job are one gate run and their times add up. A run whose lines are all `not_run` (a complete stage with nothing to do) is not counted. Every line of a full run holds `stage` (`changed` or `complete`). Every line holds `cpu_ms`: the user plus system CPU time of the step's child processes. It is 0 for a step whose commands are not measured (the issue link and the routing check, which run only small `git` reads or none). It counts only the processes the gate waits for: work done by a daemon or a container a step starts (a build daemon, `docker build`, a server left running) is not in it, so on a large repository the figure is not the whole machine cost. Lines written before the key existed have no `cpu_ms`; the report then says "at least" with their count. `FACTORY_GATE_RUN` is meant for CI only: set in your own shell, it makes every local run one gate run. "Gate runs per merged change", gate time and the slow-gate warning count only runs of `full` and `commit` mode; `edit` runs are shown as their own count ("Edit-mode gate runs"). Lines written before the key existed have none; the report counts them as "gate run not known" and leaves them out of gate time.

## The weekly report

    make report REPORT_DIR=<folder> [WEEK=2026-W42] [ROADMAP_FILE=<file>] [PR_EVENTS=no]

It runs `make pr-events` first (`PR_EVENTS=no` skips that and every `gh` call), reads the local log and every week of `LOG_ARCHIVE_DIR` (a line that is in both counts once; this also merges two lines that are identical after cleaning, even inside one log), and writes `<REPORT_DIR>/<week>.md`, replacing only that file. `WEEK` is an ISO week in UTC; the default is the last full week. `REPORT_DIR` is empty until the owner names a folder; without it the command stops with one line. The code is `factory/scripts/report.py` (the text) and `factory/scripts/weekly_numbers.py` (the figures; not named `numbers.py`, which is a module of Python's own library).

The report holds numbers, IDs, labels and pull request numbers. No prompt, no answer, no `reason`, no name. A figure that cannot be worked out says "no data yet" (it needs a later phase) or "not measured" (the data is missing), with the reason; never 0.

| Group | Figure | How it is worked out |
|---|---|---|
| Delivery | Tasks finished | tasks with a `pr_merged` in the week (by `at`); a merge with no task is not counted and is named in the unit ("not measured" if none has a task) |
| | Time per task | the task's first `run_started` to its last `pr_merged` of the week, one span per task; median, hours; a span below zero is skipped and counted |
| | Kickoff to deploy | no data yet: no `deployed` line is written while there is no deployer |
| | Waiting for first review | `pr_opened` to `pr_first_review`, for first reviews in the week; median, hours |
| | Agent pull requests merged | of the pull requests opened in the week with `by_agent: true`, the share that has a `pr_merged` by the day the report is made |
| Reliability | Reverts and incidents per merged change | "no data yet" while no `reverted` or `incident_linked` line exists anywhere in the log and archive; then `reverted` plus `incident_linked` written in the week (by `ts`), divided by `pr_merged` of the week. A late incident counts in the week it was written, and a line names the week of the pull request's merge; that week's file is not changed unless it is made again |
| Initiatives | Steps recorded, phase N | step IDs of `ROADMAP_FILE` (else `PROGRESS_FILE`) per phase: this week's when the file has headings `## YYYY-MM-DD · <ID>`, else totals |
| Vigilance | Package audit | the result (`pass`, `fail`, `skipped`, else `other`) of the week's last `dep_audit` step; the number of findings is not measured (not in the events) |
| Efficiency | Cost per delivered task | the sum of `cost_usd` of all `model_usage` lines of the week's finished tasks, divided by the tasks. It is an estimate. A line with `cost_usd` `null` makes it "at least", with the count |
| | Share of work by model | tokens (all four counts) by the `model` of `model_usage` lines of the week. The model that answered is the one in the line, so spend of a gateway fallback is counted under it |
| | Share of work by local models | the tokens (input plus output) of the week's `model_usage` lines of the local roles (`coding`, `fast`, `prices_of` `local`), over the tokens (input plus output) of all models' lines of the week, in percent. With no local line in the week: not measured |
| | Human interactions per task | `human_interaction` counts, over the finished tasks that have at least one such line; "not measured" when none has (a tool may write none) |
| | Check rounds per task | `validate_result` lines of the finished tasks, per task |
| | Gate time per merged change | `duration_ms` of the tasks' `check_step` lines with a `gate_id`, per task, split by `actor`: CI is `ci`, every other actor (agent, person, none) is the person's machine |
| | Gate machine time per merged change | `cpu_ms` of the same lines, all machines together, in CPU minutes per task; "not recorded" when none of them holds `cpu_ms` |
| | Gate runs per merged change | distinct `gate_id` of the finished tasks, per task; a run whose lines are all `not_run` is left out |
| | Share of CI minutes used by the gate | run time of `factory-check` divided by all workflow run time of the week, from `gh run list` (at most 500 runs; a busier week is cut, and the report says so in one line); not measured without `gh` |
| | Warning | one line when the week's median gate-run time is more than 1.5 times the median of the first stored week with gate runs |

`make job` writes `route_decision` lines (see `local-models.md`); the report does not count them yet.

### The cost section

Four more figures, and two more sections.

| Where | Figure | How it is worked out |
|---|---|---|
| Efficiency | Cost by model: `<model>` | `cost_usd` of the week's `model_usage` lines per model (the price file's model ID). A model with no cost in its lines shows "not known (no price)". Local lines are left out of every cost figure (see "The work of local models") |
| | Cost, all models | the sum; "at least" with the count when a line has no cost |
| Infrastructure | CI minutes, Hosting, Storage, Local model hours | typed in by hand for the week in `INFRA_COSTS_FILE`; a missing entry is "not entered". Reported apart from AI cost |
| Bill | Cost of `<month>`, Bill of `<month>`, Difference to the bill | only in the first ISO week of a month (the week whose Thursday is on day 1 to 7): last month's cost from the log, the bill typed in, and the difference in percent. No bill: "not entered" |

`INFRA_COSTS_FILE` is a YAML file:

    weeks:
      2026-W42: {ci_minutes: 120, hosting_usd: 5, storage_usd: 1, local_model_hours: 3}
    months:
      2026-09: {bill_usd: 200}

A file that is not YAML, or a value that is text or below zero, gives one line naming the file (its name only) and the key; the rest of the report is written. The log keeps 30 days, so the cost of a month is complete only if the archive holds the month. When no line of the loaded log and archive is from on or before the month's first day, the cost says "may be incomplete: the log does not reach back to the start of the month", and the difference says it is based on that cost. A month or model where no call has a cost is "not measured" (no price), never 0; when some calls have none, the figure and the difference say "at least".

What the cost means depends on `BILLING` (a setting, see `the-gate.md`). Every `cost_usd` is the tool's estimate at API prices.

- `api` (the default): the cost is an estimate of money charged by the API.
- `subscription`: Claude Code is paid for by a monthly fee, so `cost_usd` is usage priced as if it were the API. Each cost line says "API-equivalent cost; on a subscription this is not money charged" and "estimate". The report never calls it spend. The bill section shows `bill_usd` as the subscription fee and the usage as a share of it ("Share of the fee used").

Money typed in (infrastructure and the bill) is real and is not labelled an estimate. Spend caused by a gateway fallback is counted under the model that really answered, because `model_usage` names that model; no new code is needed.

## The spending limit and `make budget`

    make budget

One line for each of the UTC day and the ISO week: the usage so far, the limit or "no limit set", and the number of unknown costs; then one line for the limit of a single run. The usage is the sum of `cost_usd` of the `model_usage` lines of the local log. A line whose `cost_usd` is `null` is not in the sum; it is counted as unknown, never as 0. The settings are `BUDGET_DAY_USD`, `BUDGET_WEEK_USD` and `RUN_MAX_USD` in `.factory/config.env` (see `the-gate.md`). They ship empty, and this guide names no amount: the owner sets them. The code is `factory/scripts/budget.py`.

What a cost means follows `BILLING`, as in the report. With `subscription`, the figure is "API-equivalent cost; on a subscription this is not money charged", and the limits guard the subscription's usage allowance (one runaway agent cannot use it up), not money. `make budget` and the refusal line never call it money spent.

The limit on the day and the week is checked by the prompt hook of Claude Code, because the session start hook cannot stop a session. When a limit is reached, the prompt is refused: the hook exits 2 with one line that names the period, the two amounts and `make budget`, and writes one `budget_refused` line (`period`, `spent_usd`, `limit_usd`; no prompt text). Limits of this kind have known gaps:

- A run's own usage is written when the run ends, so a run can pass the limit while it runs. Parallel runs each look at the usage written so far, so together they can pass it by more (the spec's known limit for parallel runs).
- A line printed with exit 0 (a bad setting, an unreadable log) is on the hook's error output. Which channel Claude Code shows for a `UserPromptSubmit` hook that exits 0 was not verified, so these lines may not be shown in an interactive session; `make budget` shows the same problems.
- It is a guard rail, not a safe. When a setting is not an amount, or the log cannot be read, or the check itself fails, the prompt goes through and the hook prints one line saying so.
- The log keeps 30 days; the day and the week are always inside it.

The limit of one run, `RUN_MAX_USD`: the scripts of the starter that start `claude -p` (`make compat`, `make trial`, `make eval-checkers-claude` and the checkers it starts, `make job` and `make eval-models`) give the tool `--max-budget-usd` with the lower of this setting and their own fixed limit. A person who starts a headless run by hand can add the same flag: `claude -p "<prompt>" --max-budget-usd "$RUN_MAX_USD"`. The flag works only with `-p` (Claude Code's own help says so), and a hook cannot add a flag to a session, so an interactive session has no per-run limit; for it only the day and week limits apply. Qwen Code, OpenCode and Codex: not offered.

Runs started by `make compat`, `make trial`, `make cross-check` and the eval scripts write to the log of their own clone, so their usage is not in the person's log and does not count toward the day or week limit or the report; only `RUN_MAX_USD` limits them. The prompt hook also runs for Claude Code on a local model through the gateway, and refuses it too once the limit is reached.

What was tried (Claude Code 2.1.299, on a subscription):

- `--max-budget-usd 0.01` stops a `claude -p` run on a subscription: exit code 1, the message "Reached maximum budget ($0.01)". The run stops after the turn that passes the limit, so its usage can be above the amount.
- A `UserPromptSubmit` hook that exits 2 stops the prompt in a `claude -p` run: no model call, its line is shown in the result. The exit code of `claude -p` is then 0, so a script must read the result, not the exit code.
- A hook that exits 2 in an interactive session: not verified (needs a person's interactive session).

## The archive

The local log keeps 30 days. Older lines go to an archive: `make logs-archive`.

    make logs-archive
    make logs-archive LOG_ARCHIVE_DIR=/some/folder
    make logs-archive PRUNE=yes
    make logs-restore-test

Who runs it: a person, from a shell of their own. The guard keeps agents out of `.factory/log/`, so an agent cannot run it. No CI job runs it on a developer's log.

Where it goes: the folder in `LOG_ARCHIVE_DIR`. The environment comes first, then `.factory/config.env`, where the starter leaves it empty until the owner names one. With no folder set, with a folder that does not exist or cannot be written, or with a folder inside the repository that git does not ignore, the command stops with one line and changes nothing.

The folder holds one folder per week, by ISO week number in UTC: `<LOG_ARCHIVE_DIR>/2026-W42/`. In it, each machine has its own file, `<source>.jsonl`, and its hash, `<source>.sha256`. `<source>` is `local-` and eight hex characters of a hash of the user name and the host name; the names themselves are never written. The name is a pseudonym, not a secret: the hash is not salted, so anyone who can guess `user@host` can check a guess against it. A CI run is `ci-<run number>`. Archiving the same week twice adds only lines that are not there yet.

What cleaning keeps. Cleaning keeps what is known; it does not hunt for what is bad.

- Each line keeps the common fields and the `data` keys its kind lists, each of its type: a number, true or false, null, or a label. In the archive, a label holds only letters, digits and `_ . : / @ - [ ] +`, at most 200 characters. Counts are cleaned the same way at every depth.
- `actor` stays only when it is one of the three roles: `agent`, `ci` or `person`. Anything else, a name for example, becomes `null`, and is counted.
- `reason` stays when it is at most 300 characters of letters, digits, spaces and `_ . : / @ - [ ] + , ( ) '`. A line that still needs a reason then gets a fixed one: "The reason was removed when the log was archived."
- Everything else is dropped and counted: a key the kind does not list, a value of the wrong type, a label that is too long or holds other signs, a field that is not common.
- A line of a kind the format does not know is dropped and counted. So is a line that still breaks the format after cleaning.
- Then the gate's secret scan (`SECRET_SCAN_CMD`, with the gate's own settings) reads the cleaned lines. A line it finds something in is dropped and counted.

A value that was dropped is never written or printed. The command shows only the counts. Cleaning is not a proof that no secret is left: a secret that looks like a label and that the scan does not know gets through.

The order: read the log; clean; scan; for each week write `<source>.jsonl.new` and rename it; write the hash; read every week back and compare. Only then are local lines older than `LOG_KEEP_DAYS` taken out of the local log, by writing a new file and renaming it. If anything fails before that, the local log stays byte for byte as it was. A line that did not go to the archive (not JSON, an unknown kind, still broken after cleaning, a finding of the scan) is deleted from the local log once it is older than `LOG_KEEP_DAYS`, in the same step and only after the read-back. It is never copied anywhere, not to the archive and not to a side file, and a younger one stays. The report counts them by reason and says so in one line, never with the content of a line: "3 lines older than 30 days could not be archived and were deleted (not a known event: 1, not valid JSON: 1, secret scan: 1)." If the archive fails, nothing is deleted. The exit code stays 0. A line whose time cannot be read counts as old only when the nearest line with a time before it and the nearest one after it are both older than `LOG_KEEP_DAYS`; otherwise it stays. A hook takes a shared lock on `.factory/log/events.lock` for the moment it adds a line (it waits at most 5 seconds, then writes anyway); the trim takes the exclusive lock for the read, the rewrite and the rename only. So a line written at that moment waits and lands in the new log; one that still came in without the lock is copied into the new log. The same command removes the `run-*` and `prompts-*` files of `.factory/log/` that are older than `LOG_KEEP_DAYS` days, and says how many. The local log is made with mode 0600. A week folder with a `.sha256` and no `.jsonl` stops the run with one line.

Before it adds a line, the command checks every week it will write to: a week file that does not match its `.sha256`, or has none, stops the run with one line ("week 2026-W42 of local-… does not match its hash; run make logs-restore-test"). Nothing is written then, and the local log stays as it was. A changed archive is never hashed again as if it were good.

Keeping times are settings in `.factory/config.env`:

- `LOG_KEEP_DAYS=30`: days a line stays in the local log, and a `run-*` or `prompts-*` file stays in `.factory/log/`.
- `ARCHIVE_KEEP_MONTHS=12`: months an archive week is kept. `make logs-archive` lists the weeks whose last day is older. It deletes them only with `PRUNE=yes`.

`make logs-restore-test` reads every week back: the file's hash is the one in its `.sha256`, every line is JSON and follows the format. It prints one line per problem, naming the file and the line number but never the line, and exits 2. With no problem it says so and exits 0.

## Events from CI

The gate in CI writes its `check_step` lines to the log of the change's folder on the runner. That folder is emptied before the next job, so CI keeps them as an artifact of the run:

1. After the gate, the workflow `factory-check` runs the gate's own copy of `logs_archive.py --ci-out` on the log of the change's folder. It cleans and scans the lines the same way as `make logs-archive` and writes them to one file in the runner's temporary folder. It never follows a symbolic link, it takes the scanner from the gate's settings, and it never fails the job: whatever happens, it prints one line and ends well. A line that failed cleaning or the scan is never written.
2. The next step uploads only that file as the artifact `factory-events`, kept 90 days (GitHub's longest without a paid setting). With no file, nothing is uploaded. A failed upload does not fail the job either. A re-run of the job replaces the artifact of the first attempt (`overwrite: true`); without it, the upload would refuse the same name and the re-run's events would be lost.

Both steps run also when the gate failed. The job keeps its one right, to read the repository. GitHub stores the artifact zipped; `gh run download <run> --name factory-events` gets the file back.

To keep the events longer than 90 days, a person fetches them into the archive, where they live `ARCHIVE_KEEP_MONTHS` (12 months):

    make logs-archive FROM_CI=yes

It asks `gh` for the runs of `factory-check` of the last 90 days. For each run the archive does not have yet, it downloads the artifact with `gh run download`, cleans and scans it again (the artifact is not trusted: a program of the change ran on the same machine before the step) and adds it as `<week>/ci-<run number>.jsonl`, with its hash, read back as for the local log. A run that is in the archive already is not downloaded again. A run without an artifact (an older run, or one that wrote no event) is counted. It does not touch the local log; run `make logs-archive` without `FROM_CI` for that. Without `gh`, or without an answer, it prints one line, fetches nothing and exits 0.

In CI the gate comes from main, and so does the script of the clean step. In the pull request that adds the two steps, main's copy does not know `--ci-out` yet: the step says in one line that nothing was kept, and nothing is uploaded. The steps work from the merge on.

Not verified:

- That the artifact is stored and can be downloaded. The steps run first after the merge. The owner's repository is on GitHub's free plan, and while GitHub does not start its own machines for it, it is not known whether GitHub still stores artifacts for the jobs of our own runners.
- That a re-run of a job replaces the artifact of its first attempt, as `overwrite: true` says.
- A program of the change that still runs after the gate, or that changed the environment of the later steps, can change the file before it is uploaded. That is why the fetch cleans it again.
