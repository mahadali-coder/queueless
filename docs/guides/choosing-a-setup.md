# Choosing a setup

A **setup** is one AI coding tool on one model route. Teams differ: one has plenty of tokens for a frontier model, one has a small subscription, one has only an API key, one may not let code leave its machines. The factory's gate, guard and checkers are the same in every setup. What differs is how much of them the tool can run by itself.

**In set-up.** You do not need to pick from this page first. The Models stage of `./factory-setup` asks one question (Frontier only, Hybrid or Full local) and then a harness from that mode's list. `./factory-setup --ai` asks it again later, and `make models` shows the choice. See [setup.md](setup.md), "Models".

## The seven setups

| Setup | Tool | Model | Code stays on your machines | What is wired inside the tool |
|---|---|---|---|---|
| `claude-code` | Claude Code | Frontier model, by sign-in or API key | No, it goes to the model's host | Guard, lint warning after an edit, stop loop, checker agents, `/validate` |
| `qwen-code` | Qwen Code | The local coding model, direct | Meant to (not verified). In the trial, each answer named the model asked for: this rests on the model field Qwen Code reports plus one model per server; where Qwen Code takes that field from is not verified | The same five |
| `claude-code-local` | Claude Code | The local coding model, through a gateway (`make gateway`) | Meant to (not verified) | The same five |
| `opencode` | OpenCode | The local coding model, direct | Meant to (not verified) | The guard; read-only checker agents and `/validate` (not verified in a real run yet) |
| `codex-local` | Codex | The local coding model, through a gateway (`make gateway`) | Meant to (not verified) | The guard, on commands (the hook file now also guards the patch tool: not verified again since) |
| `codex` | Codex | Frontier model, by your own sign-in (the model and reasoning level: `./factory-setup --ai` asks them, saved as `CODEX_MODEL` and `CODEX_EFFORT` in `.factory/local.env`) | No, it goes to the model's host | The guard, on commands (the patch tool too: not verified in a real session yet); `/validate`, with its checkers run by another setup outside the session; second reviewer (`make cross-check`) |
| `opencode-frontier` | OpenCode | Frontier model, by the provider the team chooses (`OPENCODE_MODEL` in `.factory/config.env`) | No, it goes to the model's host | The guard, read-only checker agents, `/validate` (not verified in a real run yet) |

Can be the second reviewer (see `checkers.md`, "A second reviewer"): `claude-code`, `qwen-code`, `claude-code-local`, `codex`. The smoke test of `codex` is `make compat TOOL=codex`, on your own sign-in. The smoke test of `opencode-frontier` is `make compat TOOL=opencode-frontier`, with the provider's key in your shell. Its model family is the provider word of `OPENCODE_MODEL` (for example `openai`), so a reviewer of that provider counts as the same family.

"Meant to (not verified)" is the aim: the runs did not show which model answered, and we did not look at network traffic. "Wired" means we set it up. The next section says what the real runs showed.

In every setup the real gate is the same: `make check` in CI on the pull request. What runs inside the tool is early help. The rule that a person reviews before merge is kept by agreement, not enforced.

## What the real runs showed

`make compat TOOL=<setup>` starts the tool for real and checks nine things. `make compat-scorecard` prints the last saved result of each setup. These are the results we saw, each from a run on one machine:

| Setup | Result | What it means |
|---|---|---|
| `claude-code` | 9 of 9 pass | Every hook ran |
| `qwen-code` | 9 of 9 pass | Every hook ran. The hook time-out is in milliseconds, not seconds |
| `opencode` | 3 pass, 6 not offered | Only the guard exists |
| `claude-code-local` | 9 of 9 pass, seen in two single runs | The run does not show which model answered |
| `codex-local` | 2 pass, 7 not offered, seen in two single runs | Only commands are guarded |

A pass is a line that the hook wrote to a trace file. It is not the model's words. One run is not a pass rate: a model can decline, and a second run can differ.

## What the trial showed

`make trial` (see `local-models.md`) ran five small tasks and five checks on three setups, on one machine, once each:

| Setup | Tasks passed | Checks passed | Not passed |
|---|---|---|---|
| `qwen-code` | 5 of 5 | 3 of 5 | Limits and subagent model name: not tried |
| `opencode` | 5 of 5 | 4 of 5 | Limits: 1 answer of the fast model showed reasoning tokens although thinking was set off. The output cap stays `not tried`: OpenCode does not show it, so limits cannot pass. Model identity and subagent model name pass (re-run 2026-10-15, read from `opencode export`) |
| `claude-code-local` | 1 of 5 | 3 of 5 | Multi-step tool use: four tasks ended with the tool's own error `error_max_budget_usd` (the tool's per-session spending cap, judged by its estimate at paid-model prices). Limits: 5 answers of the fast model showed 2 to 4 reasoning tokens. Reasoning tokens: not verified; plain requests showed none |

In both runs, every call named the model asked for. For `claude-code-local` that comes from the gateway's log. For `qwen-code` it rests on the model field Qwen Code reports plus one model per server; where Qwen Code takes that field from is not verified. The trial chose `qwen-code` (Route B) as the way to reach local models. For `opencode` the trial now reads the model from the saved session (what OpenCode asked for, with one model per server: the same proof as `qwen-code`); the figures above are from the re-run after that change. The figures are from single runs, not a pass rate.

## The first model scorecard

`make eval-models` (see `local-models.md`, "Compare the models") runs twenty tasks, four of each kind, three times on each of three models, and scores them with plain checks. It ran once, on one machine, on 2026-10-15: 180 runs in all, 1 hour 47 minutes of wall time. The two local models cost nothing; the `sonnet` half (the baseline) cost about 4.3 USD API-equivalent: Claude Code's own cost figure for each run, at API prices, which counts the cache; not the bill. The three thresholds are: success at least 90% of the baseline's, no task failing on all three repeats, and a median time at most twice the baseline's.

| Kind | Model | Runs passed | Tasks failing all repeats | Median seconds | Est. cost (USD) |
|---|---|---|---|---|---|
| commit-message | `coding` (a local model) | 12 of 12 | 0 | 42.9 | none |
| commit-message | `fast` (a local model) | 12 of 12 | 0 | 6.15 | none |
| commit-message | `sonnet` (baseline) | 12 of 12 | 0 | 7.2 | 0.80 |
| pr-summary | `coding` | 11 of 12 | 0 | 36.65 | none |
| pr-summary | `fast` | 12 of 12 | 0 | 6.65 | none |
| pr-summary | `sonnet` | 12 of 12 | 0 | 7.5 | 0.82 |
| unit-test | `coding` | 12 of 12 | 0 | 58.0 | none |
| unit-test | `fast` | 11 of 12 | 0 | 14.65 | none |
| unit-test | `sonnet` | 12 of 12 | 0 | 9.6 | 0.89 |
| single-file-fix | `coding` | 11 of 12 | 0 | 56.1 | none |
| single-file-fix | `fast` | 12 of 12 | 0 | 13.7 | none |
| single-file-fix | `sonnet` | 12 of 12 | 0 | 7.9 | 0.85 |
| small-feature | `coding` | 10 of 12 | 0 | 57.1 | none |
| small-feature | `fast` | 7 of 12 | 1 | 17.0 | none |
| small-feature | `sonnet` | 12 of 12 | 0 | 9.85 | 0.92 |

On the five tasks held out from tuning, the success rate was 87% for `coding`, 73% for `fast` and 100% for `sonnet`. `coding` was slower than twice `sonnet` on every kind; `fast` was within the limit on every kind except that it failed `small-feature` on success rate and on one task failing all repeats. The scorecard has no cost for local models. One tool run of the `coding` role on one task took a median of 46 seconds alone, 57 seconds two at a time and 58 seconds four at a time (3 repeats each, all passed); this is a figure for running jobs side by side later, not a limit. These are single runs on one machine, not a ranking. The cells of this first scorecard carry no effort (it was made before the effort settings): `make check` reads such a cell as the tool's default effort, so a level whose effort is set (the shipped `ROUTE_T1_EFFORT=off`) gets advice that its pair was not measured, not a failure, until a scorecard measures the pair (see `local-models.md`, "Compare the models"). The next section is such a scorecard.

## The scorecard with effort

The second comparison (2026-10-16, one machine) measured model and effort pairs: `fast@off` and `fast@low`, `coding` at `off`, `low` and `medium`, and `sonnet` at `low`, `medium` and `high`. The baseline was `sonnet@high`. Twenty tasks, three repeats, 480 runs in all, 3 hours 30 minutes of wall time. Every run ran: the total cap was not reached. The three `sonnet` pairs cost about 13.1 USD API-equivalent in all (4.5 at `high`, 4.3 at `medium`, 4.3 at `low`): Claude Code's own figure for each run, at API prices, which counts the cache; on a subscription this is not money charged. Local pairs have no cost here.

A pair names the word asked for, before the role's map in `.factory/local.env` (`LOCAL_EFFORT_FAST`, `LOCAL_EFFORT_CODING`). On this machine the `fast` map sends every word as thinking off, so `fast@low` ran with thinking off, the same setting as `fast@off`: the two are one setting measured twice, and their differences below are run-to-run noise. Thinking on for `fast` was not measured (not verified).

In plain words, kind by kind (runs passed of 12, median seconds; "kept" means all three thresholds held against `sonnet@high`):

| Kind | Kept by | Not kept by |
|---|---|---|
| commit-message | `fast@off` (12, 6.5 s), `fast@low` (12, 6.5 s), `coding@low` (11, 15.3 s), `sonnet@medium`, `sonnet@low` | `coding@off` and `coding@medium`: too slow (more than twice 8.2 s) |
| pr-summary | `fast@off` (11, 7.0 s), `fast@low` (11, 7.3 s), `coding@low` (10), `coding@medium` (10), `sonnet@medium`, `sonnet@low` | `coding@off`: 9 of 12, below 90% of the baseline's 11 |
| unit-test | `sonnet@medium`, `sonnet@low` | `fast@off` (10) and `fast@low` (9): success rate; every `coding` pair: too slow (25 to 49 s against 11.7 s) |
| single-file-fix | `fast@off` (12, 18.3 s), `fast@low` (12, 17.1 s), `coding@off` (12, 25.1 s), `sonnet@medium`, `sonnet@low` | `coding@low` and `coding@medium`: too slow |
| small-feature | `fast@low` (11, 18.9 s), `sonnet@medium`, `sonnet@low` | `fast@off`: 10 of 12 and too slow; `coding@off` and `coding@low`: too slow; `coding@medium`: 10 of 12 and too slow |

`sonnet@low` and `sonnet@medium` passed every run of every kind (60 of 60); `sonnet@high` passed 59 of 60. `sonnet@low` was as fast as `high` (medians 8.3 to 12.2 s) and the cheapest, by a little. No task failed on every repeat for any pair. On the five tasks held out, the success rate was 87% for `fast@off`, 93% for `fast@low`, 100% for `coding@off`, 93% for `coding@low`, 87% for `coding@medium` and 100% for each `sonnet` pair (the 87% and 93% of `fast@off` and `fast@low` are the same setting, so the gap is noise). One run (`fast@low`, a unit test) ended without an answer; none failed at set-up. A higher effort did not make a local model better here: `coding@medium` was slower than `coding@low` on every kind and passed the same number of runs (56 of 60).

The shipped efforts follow from it by one rule (`.factory/config.env`; a test checks the rule against a copy of this scorecard, `factory/tests/data/models-scorecard-p5s14.json`):

- **T1** (`fast`; commit-message, pr-summary): the word whose cell keeps the most kinds of the level, ties to the lower effort. `off` and `low` both keep both kinds (on this machine they are the same setting, thinking off), so `off`.
- **T2** (`coding`): the same rule, on the work T2 is meant for. T2 runs no kind for now, so it is judged on the kinds the spec starts at T2: `unit-test` and `single-file-fix`. `off` keeps `single-file-fix`; `low` and `medium` keep neither (too slow). So `off`. T1's kinds do not count for T2: a level's effort should fit the work that level runs. No kind moves to T2: `unit-test` is kept by no `coding` pair, and the factory does not move a kind on its own.
- **T3** (`sonnet`): the lowest effort that keeps every measured T3 kind (`unit-test`, `single-file-fix`, `small-feature`). `low` does. The setting is per level, so T3's other kinds (`docs`, `log-sorting`, `first-review`, `test-check`, `multi-file-change`) also run at `low`; not verified for them, since the scorecard does not measure them. A team may leave those at the default by setting `ROUTE_T3_EFFORT=` empty.
- **T4** stays empty, the tool's default: its kinds (checkers, planning, architecture) are judgment work, and the scorecard does not measure them.
- **The fallback** stays empty: `haiku` was not measured.

These are single runs on one machine, not a ranking. The shipped words are a starting point: your own models may take other words (see `local-models.md`, "The effort"), and your own scorecard decides. `fast@off` and `coding@off` kept `single-file-fix`, but no kind moved down: a team may do so after its own scorecard, the factory does not do it on its own. (`fast@low` also kept `small-feature` where `fast@off` did not; they are the same setting here, so that is noise, not a reason to move it.)

## Which one for you

| Your situation | Start with | Why |
|---|---|---|
| Plenty of frontier tokens | `claude-code` | The strongest model does every part |
| A small subscription | Hybrid (below) | The frontier model plans and reviews; a local model does the long building work |
| Only an API key | `claude-code` with the key | Same files. Not verified: no run used an API key. Watch the cost line of `make compat` |
| Code may not leave your machines | `qwen-code` | Meant to keep code on your server, and every hook ran. Not verified: we did not look at network traffic |
| You already use OpenCode or Codex | `opencode`, `codex-local` | The guard works, with the limits below. Run `make check` yourself before you stop |

## Three ways to work

- **Frontier.** One setup, `claude-code`, does planning, building and checking.
- **Open-weight.** Meant to be one local setup doing all three; `qwen-code` is the one with everything wired. Only building was run. Planning, and reviewing or cross-checking with a local setup, are not verified. A local setup can be named as second reviewer; that was tested with stand-ins only. Its checker agents have a limit, see the last section.
- **Hybrid.** Claude Code plans and reviews, and hands the building to Qwen Code as a worker. The worker is a normal headless Qwen Code session in the same repository, so its own hooks (guard, stop loop) apply to it. From a Claude Code session:

      qwen -p "Do task 12 as described in docs/tasks/12.md. Run make check before you stop." -o json --yolo

  We ran this once: it worked (one run). A loop that does this for every task is not built yet.

  No hook of Qwen Code sees the tokens of such a run, so the report does not count it by itself. Save the output (`... -o json --yolo > out.json`) and add its line with `make usage-local ROLE=coding FILE=out.json` (`ROLE` is `coding` or `fast`). See `events.md`, "The work of local models".

## Setting up a local setup

The short way is one command. It installs the tool, asks for the values of step 2 and writes the files of step 4:

    ./install.sh --setup qwen-code

See `installing.md` for what it asks. The steps by hand:

1. Install the tool. The command is in `factory/tools.yaml` (`qwen-code`, `opencode`, `codex`).
2. Copy `.factory/local.env.example` to `.factory/local.env`. Fill in the address of your model server and the names of your two models. If the fast model has its own address, give it as `LOCAL_FAST_BASE_URL`. This file is never committed. Never put a key in it, and no user or password in the address: such an address is refused. An address starts with `http://` or `https://`.
3. If your server wants a key, set it in the shell: `export LOCAL_API_KEY=...`
4. Run `make ai-tools-local`. It writes the tool's files (`.qwen/`, `opencode.json`, `.opencode/`, `.codex/hooks.json`). They are not committed either: they hold your server's address.
5. Run `make compat TOOL=qwen-code` (or `opencode`). It starts the tool for real in a throwaway copy and checks each hook.

Claude Code and Codex need a gateway in front of the model server. The factory brings one, LiteLLM in Docker: `make gateway` starts it, see `local-models.md`. For `claude-code-local`, put the full path of the Claude Code settings file for the gateway in `local.env` as `GATEWAY_CLAUDE_SETTINGS`: `make gateway` writes one and prints its path. For `codex-local`, put the name of your Codex profile as `CODEX_PROFILE`. For `claude-code-local` the factory passes the path on and never reads that file. For `codex-local` the smoke test reads your Codex config to find the profile, and copies the config and the profile file into a throwaway Codex home that is deleted after the run. Your sign-in file is not copied.

## The smoke test and the scorecard

`make compat TOOL=<setup>` prints the same nine lines in every setup. Each line is one of:

| Result | Meaning |
|---|---|
| `pass` | The hook wrote its trace line. This is the proof, not the model's words |
| `fail` | The hook ran and did the wrong thing, or did not run |
| `not tried` | The model did not attempt the blocked action. Run again. It is not a pass |
| `not offered` | The tool has no hook for this check. It does not fail the run |

`make compat-scorecard` prints one table of the last saved result of each setup. It starts no tool. Run the smoke test again whenever a tool's version changes.

How a local smoke test runs:

- **It runs the tool with approvals off, in a throwaway copy** of the repository that cannot push. The tool does not ask before it runs a command or writes a file. For `codex-local` the tool's sandbox is off too.
- **`qwen-code` and `opencode` get a new, empty home folder and only a short list of your shell's variables**: what a program needs to start, and `LOCAL_API_KEY`. No other key or address from your shell reaches the session, and no proxy address either. Certificate variables (the ones a program reads to trust a private certificate) are not passed on either, so a model server behind a certificate of your own may not be reached. Not verified: we had no such server. The session uses the model server you named in `local.env`.
- **`claude-code-local` and `codex-local` run as you**, in your own home folder, with the variables of your shell (for `claude-code-local`, without your Claude Code sign-in and without the variables of that tool). Where the run goes, and whether it is billed, is decided by your own settings file or profile. The factory cannot see that.
- **Only the lines of the session itself are judged.** A line that a hook wrote after the session's first allowed stop does not count.

## What you should know before you rely on a local setup

- **The checkers are weaker.** Only `qwen-code` has checker agents on local models (`opencode` and `codex-local` have none; for `claude-code-local` the model that answered is not shown). Our rule is that the spec checker and the security checker run on the strongest frontier model. A local setup does not meet that rule. Treat their reports as a first reading, and have a person or a second model family read the change.
- **In `qwen-code` the checker agents start and can read files, but the local fast model answered in prose instead of the required JSON in 2 of 2 runs.** Not verified: whether another fast model does better.
- **A smoke test may need a second run.** A model can decline to attempt the blocked action; the line is then `not tried`.
- **OpenCode guards `bash`, `write`, `edit`, `apply_patch` and `read`, and nothing else.** A tool added by a plugin or an MCP server is not guarded. Its plugin blocks the call when the hook script cannot run or does not answer in 30 seconds.
- **Codex guards commands and its patch tool** (Codex 0.163.0: its hook fires for both). A real session with the factory's hook on the patch tool: not verified yet. When its hook script cannot start, the hook does not block, and Codex goes on with the call. The `/validate` checkers do not run inside Codex: see `factory/ai-tools/codex/README.md`.
- **A guard that crashes blocks the action, in every setup.** The hook then answers as it does for a blocked action. A hook script that cannot start at all is another matter: only OpenCode's plugin blocks then. See "What the hooks do not stop" in `ai-tool-setup.md`.
- **Qwen Code and OpenCode can name the folder a command runs in.** The guard judges the command from that folder, also when the folder is not there yet. This is covered by tests with hand-made input. In a real session: not verified.
- **OpenCode and Codex have no stop loop here.** Nothing sends the agent back when `make check` fails. You run it.
- **Qwen Code remembers.** It keeps a long-term memory in your home folder. An old session can show up in a new one. After a session ends, Qwen Code makes more tool calls (reads, and writes that the guard blocked). What they are: not verified.
- **The guard is a help, not a wall**, in every setup. See "What the hooks do not stop" in `ai-tool-setup.md`.
