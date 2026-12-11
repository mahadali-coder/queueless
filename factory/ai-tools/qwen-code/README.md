# Qwen Code adapter

Everything in the factory that knows about Qwen Code is in this folder. It is the worked example of an adapter for an open-source tool on a local model.

| Here (Qwen Code only) | What it does |
|---|---|
| `hook.sh`, `qc_hook.py` | One script for all hooks. Reads Qwen Code's hook input (its tool names are `run_shell_command`, `write_file`, `edit`, `read_file`) and hands it to the hook core |
| `qc_generate.py` | Writes `.qwen/settings.json`, the five checker agents in `.qwen/agents/` and the skills `.qwen/skills/validate/SKILL.md` and `.qwen/skills/factory/`. Run it with `make ai-tools-local` |
| `qc_compat.py` | The smoke-test driver. Run it with `make compat TOOL=qwen-code` |
| `qc_review.py` | The reviewer driver: Qwen Code as the second reviewer of `make cross-check`, for the setup `qwen-code` |

The files under `.qwen/` are made on each machine and never committed: they hold the address of the model server and the models' names, read from `.factory/local.env`. They never hold a key: Qwen Code reads the key from the variable `LOCAL_API_KEY` of the shell.

As a second reviewer, Qwen Code runs with `--approval-mode plan`, its own read-only mode, in a clean copy of the repository: the files git tracks, with no history, plus the change, the spec and the rules file. It does not start in your repository. It gets a home folder of its own and a settings file with the model server of `.factory/local.env` and no hook, so the stop loop does not run after a review. From your shell it gets `LOCAL_API_KEY` and no other key or address. Not verified: a real review run. We did not see what Qwen Code prints in plan mode with `-o json`, so the driver reads three shapes of answer and hands anything else on as it is; and the local fast model answered the checkers in prose in 2 of 2 earlier runs (see below), which a review then records as "no usable answer".

Four things differ from Claude Code, and each one cost time to find:

- An agent file needs the exact name of the model. A short name such as the ones Claude Code uses is sent to the server as it is, and the agent fails.
- The tool name `Read` in an agent file is dropped without a message. The names here are `read_file, grep_search, glob`.
- A hook `timeout` is in milliseconds in Qwen Code (seconds in Claude Code). We measured it: a hook with 1000 that slept 3 seconds left no file; with 10000 it did.
- Qwen Code keeps a long-term memory in the home folder. A test must use its own home folder, or an old session leaks into it.

Known limits, not verified further: the checker agents start and can read files, but the local fast model answered in prose instead of the required JSON in 2 of 2 runs. Whether another fast model does better: not verified.

What the guard judges, and what happens when it cannot:

- Qwen Code's shell tool can name the folder a command runs in (`directory`). The guard judges the command from that folder. Covered by tests with hand-made input; that a real session sends the folder to the hook: not verified.
- A guard that crashes blocks the action: the hook answers with exit code 2, as for a blocked action. If the hook script itself cannot start (for example `uv` is missing) or runs out of time, what Qwen Code then does: not verified.
- After a session ends, Qwen Code makes more tool calls (reads, and writes that the guard blocked). What they are: not verified. The smoke test does not count them.

The smoke test gives the session a new home folder, and from your shell only `LOCAL_API_KEY` and what a program needs to start. No other key or address from your shell reaches it.

If the team turns on Qwen Code's "trusted folders", the project must be in the trust list. If it is not, Qwen Code ignores the whole project settings file (the model and the hooks) and a headless run ends with exit code 1.

See `docs/guides/ai-tool-setup.md` and `docs/guides/choosing-a-setup.md`.
