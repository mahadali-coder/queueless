# Trying a local model

This guide is about running the factory's AI tools on models of your own: a model server on your machine or on your network. Which setups exist, and what each one runs, is in `choosing-a-setup.md`. This first part is about the gateway.

## One file for many folders: `FACTORY_LOCAL_ENV`

The facts of your models are in `.factory/local.env` of each copy of the repository. A git worktree or a CI runner has no such file of its own. Set `FACTORY_LOCAL_ENV` to the full path of a filled-in file, and the factory reads that file instead:

    FACTORY_LOCAL_ENV=/home/you/project/.factory/local.env make ai-tools-local

(On macOS your home folder is `/Users/you`.)

The path must be a full one (it starts with `/`): a relative path is refused, and the command stops with exit 2. When the variable is set, it wins over `.factory/local.env`. The file follows the same rules, and holds no key.

## The gateway

Qwen Code and OpenCode talk to a model server directly. Claude Code and Codex cannot: Claude Code asks for `/v1/messages` (the Anthropic form) and Codex asks for `/v1/responses`. Most model servers (vLLM, for one) offer only `/v1/chat/completions`. A **gateway** sits in between and translates.

The factory brings its own: LiteLLM, run in Docker, from an image pinned by its digest. It serves your two models of `.factory/local.env` under two names, one per role:

| Name at the gateway | Role | Setting |
|---|---|---|
| `local-coding` | The model that writes code | `LOCAL_CODING_MODEL`, at `LOCAL_BASE_URL` |
| `local-fast` | The fast model, for short jobs | `LOCAL_FAST_MODEL`, at `LOCAL_FAST_BASE_URL` (empty: the same address) |

It also serves the coding model under a third name, `local-helper`, that only the trial's helper agent uses (see "How to run the trial on your own models"). The tools only ever see these names. The model's own name and its address stay in `.factory/local.env` and in the gateway's files, which are never committed.

You need Docker with its compose plugin (`docker compose version`), usable without `sudo`. See `factory/tools.yaml` (`docker`).

## Start, check, stop

    make gateway
    make gateway-check
    make gateway-down

`make gateway` writes the gateway's files (below) and starts it. The first start downloads the image, about one minute. It ends when the gateway answers, and prints the path of the Claude Code settings file.

The gateway runs in a container, and reaches a model server on this machine as `host.docker.internal`. So that server must listen on more than `127.0.0.1` (for example on `0.0.0.0`; it can then be reached from your network too, unless a firewall stops it). A server that listens on `127.0.0.1` only, as some do by default, cannot be reached: `make gateway` still succeeds, and `make gateway-check` shows the problem.

`make gateway-check` asks the gateway if it is up, then asks each model one short question through it. It prints one line per role, with the time the answer took:

    gateway: up on http://127.0.0.1:4000
    coding: answered in 0.4 s
    fast: answered in 0.1 s

A problem is one line too, and the exit code is 2. The lines name the role, never the model or its address. When a model's server answers with an error, the line gives only the error's number; the gateway's log has the rest: `docker compose -p factory-gateway-<port> logs litellm`.

`make gateway-down` stops it and removes its container. Nothing of it keeps running.

## The port and the key

The gateway listens on `127.0.0.1` only, so only programs on this machine reach it. The port is `GATEWAY_PORT` in `.factory/local.env` (4000 when it is not set). For one run, give it on the command line:

    make gateway GATEWAY_PORT=4010

`make gateway-check` and `make gateway-down` then use the port the gateway was started on.

`make gateway` writes four files into `.factory/gateway/`. The folder is never committed.

| File | What it holds |
|---|---|
| `config.yaml` | Your two models, their addresses, and the effort maps (below). No key. The folder is readable by you only |
| `key` | The gateway's key, made on this machine the first time. Only you can read it |
| `claude-settings.json` | The Claude Code settings file for the gateway: its address, its key, and the two names. Only you can read it |
| `port` | The port it was started on |

If your model server wants a key, set it in the shell before `make gateway`: `export LOCAL_API_KEY=...`. It is handed to the gateway when it starts, and never written to a file.

## Claude Code through the gateway

Give Claude Code the settings file: `claude --settings <path>`, with the path that `make gateway` printed. For the setup `claude-code-local`, put that full path in `.factory/local.env` as `GATEWAY_CLAUDE_SETTINGS`; `make gateway` prints the line to add. In that file, every model name Claude Code uses is one of the two roles: the main session and the opus and sonnet agents use `local-coding`, the haiku agents use `local-fast`. Claude Code prints `unrecognized_model` once; that is harmless.

Claude Code still shows a cost at the end of a run. That is its own estimate at the prices of its paid models. A run through the gateway to your own server is not billed by Anthropic. Still, start a test run with a spending cap (`--max-budget-usd 0.50`): if a setting is wrong and the run goes to a paid model, the cap stops it.

## What the gateway changes in a request

Two fixes, in `factory/gateway/hooks.py`, both for models behind a vLLM server. Without them, the coding model of our first run answered 500 to such a request; through the gateway, it answered.

- **One system message, first.** Some chat templates (Qwen's) refuse more than one system message, or one that is not first. Claude Code sends several system blocks, and Codex sends "developer" items. The gateway folds all of them into one system message at the start.
- **The effort.** A tool asks for an effort (how hard the model thinks): `low`, `high`, `max`, `none`. A model may take only some of these and answer 500 to the others. `LOCAL_EFFORT_CODING` and `LOCAL_EFFORT_FAST` say, per model, which effort to send instead, as one JSON object. `null` switches thinking off. An effort that is not in the map, and a model with no map, pass unchanged. Example, for a model that takes only `low`, `medium` and `xhigh`:

      LOCAL_EFFORT_CODING={"none": null, "minimal": "low", "high": "xhigh", "max": "xhigh"}

  `make job` uses the same maps for its local levels: the word of `ROUTE_T1_EFFORT` or `ROUTE_T2_EFFORT` goes through the map of the level's role. A word in the map is sent as the mapped word, `null` switches thinking off, and a word not in the map is sent unchanged. `off` with no map entry switches thinking off. Qwen Code has no flag for this, so each run with an effort gets its own small settings file in the run's throwaway home folder, and Qwen Code reads it after `.qwen/settings.json` (through the variable `QWEN_CODE_SYSTEM_SETTINGS_PATH`); `.qwen/settings.json` itself is not changed. An empty effort sends nothing extra: the model runs as `.qwen/settings.json` says. If your model's server refuses the word, Qwen Code tries again for about 100 seconds and then gives up. The job counts that as "the local model did not answer", runs once on the small frontier model as usual, and its line tells you to map the word in `LOCAL_EFFORT_CODING` or `LOCAL_EFFORT_FAST` (for example `{"medium": null}` for a model that only knows thinking on or off).

The gateway also drops a field of a request that the model's server does not take, instead of failing (`drop_params`). It sends extra fields with every request: `LOCAL_EXTRA_BODY` to the coding model, and `LOCAL_FAST_EXTRA_BODY` to the fast model (empty: the fast model gets `LOCAL_EXTRA_BODY` too). So thinking can be on for one model and off for the other:

      LOCAL_EXTRA_BODY={}
      LOCAL_FAST_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}}

Qwen Code takes the same two settings. `LOCAL_PROVIDER` says how the gateway talks to your server: `hosted_vllm` for vLLM (the default), `openai` for any other server with OpenAI-style chat completions.

## How to run the trial on your own models

`make trial` tells you whether a setup can do real work on your models, and which model really answered. It runs five small tasks, each made for the trial, in `factory/evals/trial/`:

| Task | What the tool must do |
|---|---|
| `fix-failing-test` | Fix a failing unit test |
| `add-function` | Add a function and its test |
| `change-shared-function` | Change a function that two files use |
| `read-test-run` | Read a failing test run and fix the cause |
| `rename-setting` | Rename a setting and update its readers |

Each task has its starting files, an instruction, and a check command whose exit code is the score. Each runs in its own throwaway clone of the repository, removed after: your files are not touched. A last short run asks the tool to start a helper agent that has its own model.

1. Fill in `.factory/local.env` and run `make ai-tools-local`.
2. Run the smoke test of the setup first: `make compat TOOL=<setup>`. The trial takes "hooks and gate" from its saved result.
3. For `claude-code-local`, start the factory's gateway: `make gateway`. The trial reads the gateway's own log, so it must be this gateway, not another one.
4. Run the trial:

       make trial TOOL=qwen-code
       make trial TOOL=claude-code-local
       make trial TOOL=qwen-code TASK=fix-failing-test

   The last line runs one task only: its report is `trial-<setup>-<task>.json`, and "multi-step tool use" is then `not tried`, as it needs all five. Each session may take up to 20 minutes. After each task the trial compares `git status --porcelain` of this repository with its state before the task, and a task that changed it fails; the check is strongest when the trial starts from a clean tree. It spends tokens like `make compat`; Claude Code stops each session above its spending cap. A trial runs code the model wrote, as you, with your files and your shell's variables, as `make compat` does.
5. Read `.factory/reports/trial-<setup>.json`, and stop the gateway: `make gateway-down`.

The report has one row per task (finished, passed, the reason when not, seconds, the roles that answered) and five checks:

| Check | Passes when | Read from |
|---|---|---|
| Multi-step tool use | All five tasks finish with no protocol error | The tool's exit, its answer, the hook trace |
| Hooks and gate | `make compat` passed | `.factory/reports/compat-<setup>.json` |
| Model identity | Every call was answered by the model asked for (a coding call answered by the fast model fails), and each server lists one model | `claude-code-local`: the gateway's log. `qwen-code`: the model field of each answer in the tool's JSON output. `opencode`: `opencode export` of the session, which names the model OpenCode asked for in each answer; with one model per server that is the same proof as Qwen Code's, and it is not a measure of what the server ran |
| Limits | No task ran past its time limit, no call wrote more than its output cap, thinking is on or off as `LOCAL_EXTRA_BODY` and `LOCAL_FAST_EXTRA_BODY` say | The same |
| Subagent model name | The helper agent's model name reaches the model unchanged | `claude-code-local`: the gateway's log; the helper asks by its own name, `local-helper`, which Claude Code's settings file never names, and another name of the coding model during the helper's run fails. `opencode`: the helper agent (its own model, read-only tools) has its own saved session, which the trial exports too. `qwen-code`: the model field of the helper's answers. Qwen Code does not always print them; its own count of the models it asked for is not proof, so the check is then `not tried` |

A protocol error is a model that answers in prose where a tool call belongs (the task fails and the tool made no command and no edit), or tool-call or thinking text left in the final answer. A server that is down, slow, or answers in another form makes that task "not complete" with the reason; the trial goes on with the next task. A check that could not be judged says `not tried` with the reason, and the whole run is then "not complete": that is not a pass. A gateway log or a server's model list that cannot be read gives `not tried`, never `fail`. When a tool stops with an error, `make trial` keeps the tool's own error in its report, and `make compat` prints it with the session's note, only for a setup that masks names (`claude-code-local`, `qwen-code`; the others show at most a short label like `error_max_budget_usd`); for Claude Code that is the `subtype` and `result` of its JSON answer, not only the first line of its error output. Names and addresses are masked in it, and it is cut at 200 characters.

The report and the screen name the roles (`coding`, `fast`), never a model's name or an address. `make trial TOOL=claude-code` runs the same tasks on the paid models, as a yardstick; `TOOL=opencode` reads which model answered, and the reasoning tokens, from the saved session (`opencode export`); if that export fails the three checks that need it are `not tried`, with the reason. OpenCode shows no output cap, so the output-cap part of limits stays `not tried` and limits cannot pass on OpenCode; time and thinking are judged. `TOOL=codex-local` runs the tasks too, but which model answered is not read for it.

## The route the trial chose

We ran the trial on two routes. Route A is Claude Code through the gateway; Route B is Qwen Code straight to the model servers. The rule is: use Route A if it passes all five checks, otherwise use Route B. Route A passed 3 of 5 (hooks and gate, model identity, subagent model name). It passed the same 3 in the first run and again on 2026-10-15, with the tool's own error kept in the report. The subagent pass is proved now: the helper asked by its own name, `local-helper`, which Claude Code's settings file never names, and the gateway saw that name unchanged in 3 calls.

Two checks failed. Multi-step tool use: only 1 of the five tasks passed. Four of the five tasks ended with the tool's own error `error_max_budget_usd`: Claude Code stopped each after 224 to 378 seconds because its estimate of the cost, at paid-model prices, passed the 2.00 US dollar cap that `make compat` and `make trial` give each session. That estimate is the tool's own, at paid-model prices. Whether the tasks would have finished with a higher cap is not tried.

Limits: 5 answers of the fast model showed 2 to 4 reasoning tokens each although thinking was set off, as in the first run. Plain requests to the fast model through the gateway showed 0 reasoning tokens and no reasoning field: 8 requests in the chat form, with and without a tool, and 2 in the `/v1/messages` form (the form Claude Code uses), both without a tool. So these tokens are not seen as real thinking; what they are is not verified.

The run first failed in `make compat` because the settings file in `GATEWAY_CLAUDE_SETTINGS` was one that an earlier gateway had written, with that gateway's key; the gateway answered "No connected db" and Claude Code printed only its harmless `unrecognized_model` line, so the compat report did not show the cause (`make compat` now keeps the tool's own error from that JSON answer). Point `GATEWAY_CLAUDE_SETTINGS` at the file the current `make gateway` printed.

Route B passed 3 of 5 (multi-step tool use, hooks and gate, model identity; limits and subagent model name were not tried; its model identity rests on the model field Qwen Code reports plus one model per server, and where Qwen Code takes that field from is not verified) and finished all five tasks. So the decision is Route B.

OpenCode was tried on 2026-10-15, as a comparison only (the rule names Routes A and B), and run again the same day after the routing changes. OpenCode passed 4 of 5 (multi-step tool use, hooks and gate, model identity, subagent model name) and finished all five tasks, each in under 30 seconds. Model identity (30 calls) and the subagent model name (2 answers of the helper agent, from the fast model) are read from `opencode export` and now pass. Limits failed: 1 answer of the fast model showed reasoning tokens although thinking was set off; the output cap was not tried: no call showed one, so limits cannot pass on OpenCode. `make compat TOOL=opencode` again showed 3 pass and 6 not offered. Why it was faster than Qwen Code on the same model is not verified.

The gateway stays, and Route A is not dropped; the result above is a single run and the route is not changed by it. Which job goes to which model: see "Which model does which job" below.

## Which model does which job

Fixed rules choose the model for each job. A model never chooses its own level. Two files hold the rules:

- `factory/routing.yaml` defines five levels once and says which kind of job goes to which level, one line per kind. It names no model.
- The `ROUTE_` lines of `.factory/config.env` say which model each level uses: a local model by its role (`coding`, `fast`), a frontier model by its Claude Code alias (`haiku`, `sonnet`, `opus`). One line each, with a comment above it.
- T3 and T4 are hosted levels, but `ROUTE_T3_MODEL` and `ROUTE_T4_MODEL` may name a local role instead of an alias. That level then runs on the local model as T1 and T2 do: Qwen Code on the role, no cap, the local effort words (`off` too), a `model_usage` line with cost 0. `ROUTE_FALLBACK_MODEL` takes an alias or `none`. The `local` profile (`make models PROFILE=local`) sets T3 and T4 to `coding` and the fallback to `none`, so no job sends code to a hosted model. The line picks the model of a level, never the level: `routing.yaml` still decides that.

| Level | Runs on | Setting | Kinds of job |
|---|---|---|---|
| T0 | a program, no AI | none | `format`, `lint-fix` |
| T1 | the local model, effort `off` (thinking off) | `ROUTE_T1_ROLE=fast`, `ROUTE_T1_EFFORT=off` | `commit-message`, `pr-summary` |
| T2 | the local model, effort `off` (thinking off), output capped | `ROUTE_T2_ROLE=coding`, `ROUTE_T2_EFFORT=off` | none for now |
| T3 | the frontier mid tier | `ROUTE_T3_MODEL=sonnet`, cap `ROUTE_T3_CAP_USD=0.50`, effort `ROUTE_T3_EFFORT=low` | `docs`, `log-sorting`, `unit-test`, `single-file-fix`, `first-review`, `test-check`, `small-feature`, `multi-file-change` |
| T4 | the frontier top tier | `ROUTE_T4_MODEL=opus`, cap `ROUTE_T4_CAP_USD=2`, effort `ROUTE_T4_EFFORT=` (default) | `spec-check`, `security-check`, `planning`, `architecture` |

The efforts come from the comparison of 2026-10-16 (see `choosing-a-setup.md`, "The scorecard with effort"): `off` for T1 and T2, `low` for T3. T3's other kinds (`docs`, `log-sorting`, `first-review`, `test-check`, `multi-file-change`) also run at `low`, which is not verified for them: the scorecard does not measure them, and a team may leave `ROUTE_T3_EFFORT` empty to keep the default. T2 runs no kind yet, so its effort is judged on the work it is meant for (`unit-test`, `single-file-fix`). T4 and the fallback keep the default: T4's kinds are judgment work, which the scorecard does not measure, and `haiku` was not measured. They are a starting point: your own models may take other words, and your own scorecard decides.

Some kinds sit higher than the work alone would need, on purpose. `unit-test` and `single-file-fix` sit at T3, not T2, because the first scorecard said so (see "Compare the models"). `docs`, `log-sorting`, `first-review` and `test-check` sit at T3 because the scorecard does not measure them yet, and a kind stays on a local model only when a scorecard says the model meets the thresholds for it. Do not move any of them down without a scorecard that judges it.

Run one job with `make job KIND=<kind> INPUT=<file> [MARK=judgment]`. The input file holds the job's prompt: UTF-8 text of at most 100 KB. The command prints the level, the role or alias it runs on, the time it took, and where the answer was written: `.factory/jobs/<id>.txt`, which git ignores. Each attempt adds one `route_decision` line to the event log: the kind, the mark, the level, the role or alias that answered, the effort it ran at, the time, the token counts and the result. Never the prompt, the answer or a model's ID. A local job runs Qwen Code headless (Route B) on the role's model, with a throwaway home folder, as `make compat TOOL=qwen-code` does; run `make ai-tools-local` first. A frontier job runs `claude -p` on the alias and always stops above the level's cap (`--max-budget-usd`), or above `RUN_MAX_USD` when that setting is lower (see `events.md`); the first line of `make job` shows the cap in force. A T3 or T4 job runs `claude -p` in your own repository, so its shell commands follow that repository's own Claude Code permission settings, which Claude Code reads only in a folder you have trusted; `make job` adds no rule of its own. The scorecard's `sonnet` ran with `--allowedTools Bash(python3:*)` and could run the tests. Whether a T3 job of `make job` can run the tests is not verified.

The rules:

1. **The mark.** A person marks a task by putting the `routine` or `judgment` label on its issue (the labels of `make labels`). A model never sets this mark for its own task, so `make job` reads it from the issue itself, with `gh issue view <number> --json labels`, when the task (`FACTORY_TASK_ID`, else the branch name) is an issue number. Only a job whose issue carries the `routine` label runs at its kind's level. `MARK=routine` on the command line proves nothing by itself. `MARK=judgment` is always taken, and asks no one: it only makes a run safer. With no label, no issue number, or `gh` missing or failing, the job runs as judgment at T4 and prints one line why: "the issue is not labelled routine by a person", with the reason. The task is bound to the branch: on a task's branch, that task's issue is read (the branch `42-login` reads issue 42; the issue number is the task itself when it is only a number, else its leading number before a `-`), and a `FACTORY_TASK_ID` with another issue number makes the job run as judgment, with the reason "the task in the environment does not match the branch". Only when the branch names no task (for example on `main`) is `FACTORY_TASK_ID` used, and it is then trusted as given. The label must be set by a person. An agent whose `gh` sign-in can label issues could set it itself, so an agent should not hold such a sign-in (rule R3 of the roadmap: an agent holds no key that can write). Know this about a local `make job` session: it runs Qwen Code with every tool allowed, in your working repository, as you. Its throwaway home folder hides your settings and drops your keys from the environment, but it is not a box: your files can still be read by their full path, and so can your own sign-ins, such as that of `gh`. A real box is a later practice.
2. **Programs.** A kind whose level runs a program (T0: `format`, `lint-fix`) stays at T0 whatever the mark: a program has no model to choose. The job says so.
3. **Checkers.** The spec and security checkers never run below T4, whatever `routing.yaml` says. The one exception: a project that works the fully open-weight way sets `ROUTE_OPEN_WEIGHT=yes`; there the checkers run on the local `coding` model, and `make job` and `make routes` say so.
4. **An unknown kind** stops the job with the list of known kinds. A job never runs local by default.
5. **The fallback.** When the local model does not answer (the server refuses, the session times out, Qwen Code ends with an error, or its output is not in Qwen Code's form), the job runs once on `ROUTE_FALLBACK_MODEL` (`haiku`), stopped above `ROUTE_FALLBACK_CAP_USD`. Its event says `fallback: true`, and the job prints "the local model did not answer; the small frontier model did". A fallback that fails ends the job. With no local model set up (no `.factory/local.env`, or its three model lines left empty, as a team without local models leaves them), every job goes to frontier models: a T1 or T2 job runs on the same fallback model and cap from the start, prints one line that says no local model is set up, and its event says `fallback: true`. A `.factory/local.env` that is half filled or wrong, or missing Qwen Code files, is a setting to fix, not a model that did not answer: the job fails and says what to run. A project with `ROUTE_OPEN_WEIGHT=yes` has no frontier model, so it never falls back and never moves up to a hosted level; it moves up to a T3 or T4 that names a local role. With `ROUTE_FALLBACK_MODEL=none` no fallback runs either: the local attempt that did not answer fails, its event says `fallback: false`, the job prints that no hosted model ran, and a job with no local model set up runs on the local runner and fails with the setting to fix.
6. **The check after a local session, and the move up.** After a local session that changed files, `make job` runs the full gate (`check.sh --full`, the same gate as the Stop hook) with the job's IDs. A pass ends the job. A job moves up one level only on a clear failure: the check still failing after two local attempts (`move_up.local_attempts`; the second attempt gets the first failure output), lint still failing (at once), or more than three files touched (`move_up.max_files`; at once, with no gate run). The next level gets the last failure output, cut to 4000 characters, after the prompt; never the model's answer. A hosted level (T3 or T4 on an alias, the fallback) that fails ends the job: a job never goes back down. A T3 or T4 on a local role moves up as T1 and T2 do. Each attempt is one `route_decision` line, numbered by `attempt`. A failed attempt's file changes stay for the next attempt: the next attempt starts from the files as the last one left them, and nothing is undone.
7. **The Stop hook in a `make job` session.** Qwen Code headless waits only about 60 seconds for a hook and the gate takes minutes, so `make job` gives its local session `FACTORY_JOB_CHECKS=router`: the Stop hook then lets the session stop at once and logs one `check_step` line with the result `skipped`, and `make job` runs the gate itself after the session. Interactive sessions, and the frontier runs of `make job`, do not have this variable, so their Stop hook runs the gate as before.
8. **The effort and the output cap.** Each level names an effort setting in `routing.yaml` (`ROUTE_T1_EFFORT` ... `ROUTE_T4_EFFORT`, and `ROUTE_FALLBACK_EFFORT` for the fallback), and `make routes` shows it. The words are `low`, `medium`, `high`, `xhigh` and `max`, as Claude Code's `--effort` takes them, and `off` (thinking off) for the local levels only (T1, T2, and T3 or T4 on a local role): Claude Code has no off. An empty line, or no line (a project made before this setting), means the tool's or the model's own default, and the event says `default`. Any other word (`on`, `HIGH`, a typo) stops the job before it runs, with one line that names the setting and the allowed words, never the value: Claude Code itself would only warn and run at its default, and the run would be billed. The fallback runs with `ROUTE_FALLBACK_EFFORT`, not with the effort of the local level it fell back from. A frontier level's word goes to Claude Code as `--effort <word>`; an empty one adds no flag. A local level's word goes through its role's `LOCAL_EFFORT_CODING` or `LOCAL_EFFORT_FAST` map and is sent to the model (see "The effort" above). The output cap of T2 is written in `routing.yaml`; the local model's own settings in `.factory/local.env` decide it today (not verified per job).

What the event cannot tell yet: its `actor` comes from `FACTORY_ACTOR` in the environment, and a command run with no such variable is counted as `person`, so a job an agent starts outside the AI tool's hooks may say `person`. The count of files a job touched (`files_touched`) compares each changed file's content before and after the job, so a file already changed before the job counts when the job changes it again. A session that changed no file is not checked: a fix job whose model changed nothing ends as answered.

### Change which model does what

`make routes` prints the table in force: each kind, its level, the model or role, where it runs, and the cap per run. Run it after each edit to see the effect at once. `.factory/config.env` is a control file: a person changes it, not an agent.

The three edits made most often:

1. **Another frontier model for a level.** In `.factory/config.env`, change `ROUTE_T3_MODEL=sonnet` to `ROUTE_T3_MODEL=opus` (or `haiku`, or a local role `coding` or `fast` to run T3 on the local model, with a local effort word). The same for `ROUTE_T4_MODEL`; `ROUTE_FALLBACK_MODEL` takes an alias or `none`. For a local level, `ROUTE_T1_ROLE=coding` makes T1 use the coding model.
2. **Another cap.** Change `ROUTE_T4_CAP_USD=2` to, say, `ROUTE_T4_CAP_USD=1.50`. A run stops above its cap.
3. **A kind moved to another level.** In `factory/routing.yaml`, under `kinds:`, change `commit-message: T1` to `commit-message: T3`.

A setting that names a model or role that is not allowed stops `make job` and `make routes` with one line: the file, the line number, the setting, and the allowed values. The wrong value is not shown again, in case it was a private name.

### Profiles: `make models`

The Models stage of `./factory-setup` writes the profile you choose; `./factory-setup --ai` changes it later. See [setup.md](setup.md), "Models".

Three files in `factory/profiles/` (`frontier.env`, `hybrid.env`, `local.env`) each hold the whole set of model settings of one mode: the `ROUTE_` lines, `NEXT_MODEL` and `SPEC_REVIEW_WHERE`. `frontier` is the settings above. `hybrid` builds with the local `coding` role (a `judgment` issue at T4, `opus`) and reviews in CI. `local` sets `ROUTE_OPEN_WEIGHT=yes`, builds on `coding` and reviews on this machine (`SPEC_REVIEW_WHERE=machine`); T3 and T4 run on the local `coding` role and `ROUTE_FALLBACK_MODEL=none`, so no job goes to a hosted model.

`make models` prints the profile recorded in `.factory/config.env` (`MODEL_PROFILE`), the same table as `make routes`, and each line that differs from the profile. With `MODEL_PROFILE=local`, `make models` and `make doctor` print one warning line when the checker model's address (`CHECKER_MODEL_URL`, from the environment or `.factory/local.env`) is not on this machine or a private address, or does not resolve here: the spec review would send the code off your machines. It is advice; neither command fails for it. `make models PROFILE=<name>` lists the lines it would change and writes them after a yes. A person runs it; an agent's shell is refused, as `.factory/config.env` is a control file. When the switch moves `SPEC_REVIEW_WHERE` away from `ci` or back, it prints the `gh variable` lines for you to run; it never runs them.

## Compare the models

`make eval-models [MODELS=coding,fast,sonnet] [REPEATS=3]` runs twenty small tasks on each model and writes one scorecard, `.factory/reports/models-scorecard.json` (not committed), and prints it as a table by role (`coding`, `fast`) and alias (`sonnet`). It starts the local models and a frontier model for real, so it takes time and spends tokens: every frontier run stops above `COMPARE_CAP_USD` (0.50), or above `RUN_MAX_USD` when that is lower. It is advice, not part of any check. The settings `COMPARE_MODELS`, `COMPARE_REPEATS`, `COMPARE_CAP_USD` and `COMPARE_BASELINE` in `.factory/config.env` set the defaults; the two options on the command line win.

Each name in the list is a run name: a model, or a model, `@` and an effort, such as `make eval-models MODELS=fast@off,coding@medium,sonnet@low,sonnet@high`. The model is a role (`coding`, `fast`) or an alias (`haiku`, `sonnet`, `opus`); the effort is one of `off`, `low`, `medium`, `high`, `xhigh`, `max` (`off` only for `coding` and `fast`: Claude Code has no off). A name without an effort runs at the tool's own default. Any other name stops the command before it runs, and the name is not shown. A name given twice runs once. Each pair is run as `make job` runs a level with that effort (see "The effort and the output cap" under "Which model does which job"), and the scorecard keeps one cell per run name. The effort in a run name is the word asked for, before the role's `LOCAL_EFFORT_CODING` or `LOCAL_EFFORT_FAST` map: when the map sends two words the same way (a model that takes only on or off), their two cells are one setting measured twice. `COMPARE_BASELINE` (default `sonnet`) names the run the others are compared to, such as `sonnet@high`; it must be one of the run names, or the command stops before any run starts and before anything is spent. Only a run of local models alone may leave the default out: the scorecard then gives no verdicts. A run with any frontier model must name its baseline among its run names.

The tasks are in `factory/evals/models/`: four of each kind of job (`commit-message`, `pr-summary`, `unit-test`, `single-file-fix`, `small-feature`), made of generic code with invented names. Each has starting files, an instruction and a `check.sh` that fails on the starting files. Tasks that write code are scored by running the tests and some hidden checks. Tasks that write text are scored by plain rules, not by a judge model: a commit message needs a first line of 10 to 72 characters that starts with a capital letter, has no full stop, no markup and names what changed; a summary needs 2 to 5 sentences, 20 to 110 words, no markup or list, and the points the task names; tests written by a model must pass, there must be three new ones, and they must fail on three wrong versions of the code. This is cheaper and repeatable, and weaker than a judge. One task of each kind (five in all) is held out: never use it to tune a prompt. The scorecard lists them apart, with each model's success there.

For each kind of job and each model, the scorecard shows the success rate, the tasks that failed on every repeat, the median seconds and an estimated cost. The cost is an estimate. For a frontier model it is Claude Code's own figure for each run, at API prices, which counts the cache; when a run gives no figure, it is the input and output tokens times the price list `factory/ai-tools/prices.yaml`, as in `events.md`. It is not the bill, and a local model has none. The baseline is `COMPARE_BASELINE` (`sonnet` unless set). A run keeps a kind of job only if all three hold: its success rate is at least 90% of the baseline's on that kind, no task of that kind fails on every repeat, and its median time is at most twice the baseline's. A kind that misses one moves up one level in `factory/routing.yaml`; when the level above runs the same local role (full local: T3 and T4 both on `coding`), moving up changes nothing, so the line names the level's effort setting and a stronger model for that role (`LOCAL_CODING_MODEL` in `.factory/local.env`) instead. `make check` keeps it so: its `routing` step reads the scorecard and looks, for each kind, at the cell of the pair its level really uses: the level's role or alias and its effort setting (`fast@off` when `ROUTE_T1_EFFORT=off`, the plain `sonnet` when `ROUTE_T3_EFFORT` is empty). It fails, naming the kind, the level, the pair and the threshold, when that cell missed one, for a kind at a local level (a T3 or T4 on a local role counts as one, judged by the role's cell such as `coding@off`) and for a kind at a frontier level that the scorecard measured. With no scorecard, or one it cannot read, the step compared nothing: it prints `not run` with one advice line, and a step not run never fails the gate (unknown is not zero). A kind whose pair has no cell (for example a scorecard made before the effort settings, whose cells carry no effort, while `ROUTE_T1_EFFORT=off`) gets one advice line, "<kind> at <level> uses <pair>; the scorecard did not measure it", never a failure; so does a kind kept local that the scorecard does not measure. A kind at a frontier level that the scorecard does not measure is not named. The starter keeps no such kind: the four kinds the scorecard does not measure sit at T3. The first scorecard moved `unit-test` and `single-file-fix` from T2 to T3, because the `coding` model's median time was more than twice the baseline's. The `fast` model met every threshold on those two kinds, so a team may instead set `ROUTE_T2_ROLE=fast` and move them back to T2; the factory does not do this on its own. The frontier runs also have a total cap, `COMPARE_TOTAL_CAP_USD` (15): the command keeps a running total of what Claude Code reports as the cost of each run (its own figure, which includes the cache; else an estimate from the token counts). Before each frontier run, if the total plus one run's cap could pass the limit, the run is not started, it is listed as "not run (total cap)" and the scorecard says it is incomplete. The first line printed gives the per-run cap and the worst-case total for the models and repeats chosen; each frontier pair (`sonnet@low`, `sonnet@high`) counts as a model of its own there and in the total cap.

What each run gets: a local run works in a throwaway folder with copies of `.qwen` and `.factory/local.env` (the local files are copied only there, never into a frontier folder). A frontier run is given `--allowedTools Bash(python3:*)` on the command line (a settings file in a new folder is ignored, since the folder is not trusted): it may run `python3` commands and nothing broader, so `sonnet` can run the tests as the local models can. `make job` adds no such rule (see "Which model does which job"). The copied `.qwen` hooks point at a script that is not in the throwaway folder; this is not verified, and the first real local run must be checked for it. A run whose runner stops with an error counts as failed, with the time it really took, and that time is in the median.

The report names a model by its role or alias and the effort it ran at, never by a private name, and holds no task text and no answer.

## How to check a local model's licence

Before a local model takes real work, check its licence. A model is acceptable for now when its weights, or the weights it was made from, are published on Hugging Face. The check still records the licence and what it says about offering the starter to customers. It does not block.

1. **Find the base model.** Many local models are a fine-tune or a faster copy of another model. Open the model's page on Hugging Face and look for the line "Finetuned from", "Quantized from" or "Base model". Follow it until you reach the model that was first published. Write down its page address.
2. **Read its licence.** On that page, read the licence name in the card's header, then open the licence text itself (the link, or the `LICENSE` file). Write down the name and the version. Find the clause that says who may use, copy and give the model to others, and copy it word for word. If you cannot open the page or the text, write "not verified". Do not guess.
3. **Note the use limits.** Look for what the licence does not allow or asks of you: a list of banned uses, a size or income limit, a duty to ship the licence text or a notice, a ban on using the maker's name, a rule that the same terms pass on to anyone who gets the model. Say in one line if the starter may be offered to customers with the model, and why.
4. **Record it.** Save one entry per model: its role, base model, page address, licence name and version, the deciding clause, the use limits, one line on offering the starter to customers, and the date you read it. Name the model by its base model, never by its address. Keep the entry with the evidence of the step, and say "not verified" where you could not read.

Do the check again when a model changes, and when its maker changes the licence.

## The risk

A gateway sees every prompt and every answer: your code, your files, what the tool reads. That is why it listens on this machine only, and why its key is made on each machine and kept out of git. It has no database, and it keeps no copy of a request. Its admin screen is switched off; the page still loads, and we did not check what happens when you sign in. Its log has one line per request, and two `factory-call` lines per call for `make trial` (the model name asked, the model that answered, token counts). The factory's own `factory-call` lines never hold a request's text; LiteLLM's own error lines were not checked for that.

The image is the one pinned in `factory/gateway/compose.yaml`, by its digest, so the image that runs is the one that was pinned and tried here; its signature was not checked. LiteLLM is never installed from PyPI: two of its releases there (1.82.7 and 1.82.8) carried malware. To move to a newer version: read its release notes, take the digest of its image from `ghcr.io`, and change it in `compose.yaml` and in `factory/tools.yaml` together. Then run `make gateway` and `make gateway-check` again.

What we have not verified: that the gateway sends nothing anywhere but to your model servers (we did not watch its network traffic); Docker on macOS; Codex through this gateway (Codex was not installed on the machine of the first run).
