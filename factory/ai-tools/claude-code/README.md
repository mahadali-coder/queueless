# Claude Code adapter

Everything in the factory that knows about Claude Code is in this folder. The rest of `factory/` works with any AI tool.

| Here (Claude Code only) | What it does |
|---|---|
| `hook.sh`, `cc_hook.py` | One script for all hooks. Reads Claude Code's hook input and hands it to the hook core. After the guard said yes, it allows only the `/validate` steps `collect` and `report` without asking (issue #150; see `docs/guides/checkers.md`) |
| `cc_generate.py` | Writes `.claude/settings.json`, the five checker agents in `.claude/agents/`, the skills `.claude/skills/validate/SKILL.md` and `.claude/skills/factory/` (from `factory/ai-tools/skills/factory/`), and the generated part of `factory/ai-tools/claude-code.json`. Run it with `make ai-tools` |
| `cc_compat.py` | A smoke test that starts Claude Code for real. Run it with `make compat` |
| `cc_eval_runner.py` | Lets the checker eval run each checker as its Claude Code agent. Run it with `make eval-checkers-claude` |
| `cc_review.py` | The reviewer driver: Claude Code as the second reviewer of `make cross-check`, for the setups `claude-code` and `claude-code-local` |

| Tool-neutral (used from here) | Where |
|---|---|
| What a hook does (guard, edit check, stop loop, trace line) | `factory/scripts/hook_core.py` |
| The gate and the guard | `factory/scripts/check.sh`, `factory/scripts/guard.sh` |
| The stop loop's rules | `factory/scripts/stop_loop.py` (the limit of three rounds, the start record, the decision, the handover report) |
| The checker prompts and model levels | `factory/validators/` |
| The steps of `/validate` | `factory/validators/validate.md`, `factory/scripts/validate.sh` |

The files under `.claude/` are generated. Do not edit them by hand: change the source and run `make ai-tools`. A test fails when a committed file differs from what the generator writes (`make ai-tools AI_TOOLS_ARGS=--check` is the same check).

As a second reviewer, Claude Code runs headless as one agent, in a clean copy of the repository: the files git tracks, with no history, plus the change, the spec and the rules file. It does not start in your repository. The driver writes the agent file there, and puts a settings file in the copy that turns every hook off. Its `tools:` line lists only tools that read (`Read`, `Grep`, `Glob`), the same line as the committed checker agents; no hook runs. For `claude-code` it runs as you, with your own sign-in, and each question stops at 1.00 US dollar by the tool's own estimate. For `claude-code-local` your gateway settings file is passed on and never read, and the session gets a config folder of its own, so it cannot use your sign-in. Not verified: a real run of `claude-code-local` as a reviewer, and whether an agent with `model: inherit` takes the model of your gateway.

To add another AI tool: make a folder next to this one with a `Tool` (see `hook_core.Tool`), a `hook.sh`, a generator and a smoke-test driver. `factory/ai-tools/qwen-code/` is the worked example. The guard's list of control folders (`CONTROL_DIRS` in `factory/scripts/guard.py`) gets the new tool's settings folder.

The adapter must tell the guard and the stop loop where the project is. Here that is Claude Code's `CLAUDE_PROJECT_DIR`; the hook passes it to the guard as `FACTORY_ROOT` and uses it as the root for the stop loop and the edit check. Do not take the root from the folder of the tool call: that folder follows every `cd`.

See `docs/guides/ai-tool-setup.md`.
