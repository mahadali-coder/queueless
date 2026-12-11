# OpenCode adapter (the guard, read-only checker agents, `/validate`)

| Here | What it does |
|---|---|
| `hook.sh`, `oc_hook.py` | Reads one tool call of OpenCode (`bash`, `write`, `edit`, `apply_patch`, `read`) and asks the guard |
| `oc_generate.py` | Writes `opencode.json`, the plugin `.opencode/plugins/factory-guard.js` and one checker agent per checker in `.opencode/agents/`. Run it with `make ai-tools-local` |
| `oc_compat.py` | The smoke-test driver of `opencode` (local models). Run it with `make compat TOOL=opencode`. `make trial TOOL=opencode` reads the model of each answer and the reasoning tokens from `opencode export`, and writes a helper agent (`.opencode/agent/`) with its own model. OpenCode shows no output cap: that check stays `not tried` |
| `oc_frontier_compat.py` | The smoke-test driver of `opencode-frontier` (a frontier model). Run it with `make compat TOOL=opencode-frontier` |

## Two setups, one adapter

- **`opencode-frontier`**: set `OPENCODE_MODEL` in `.factory/config.env` to `<provider>/<model>`, as OpenCode names it (for example `anthropic/<model>` or `openai/<model>`). OpenCode reads the provider's key from your shell (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_GENERATIVE_AI_API_KEY`). The checkers use the same model as the session.
- **`opencode`**: leave `OPENCODE_MODEL` empty and fill `.factory/local.env`. `opencode.json` then names the local coding model, and lists the fast model for the trial's helper agent. Each checker agent names the model of its level's role (`factory/validators/models.yaml`, column `local`).

When `OPENCODE_MODEL` is set, it wins, and `make ai-tools-local` says so: `opencode: frontier model <value> (OPENCODE_MODEL)`. With neither, it stops with one line that says what to set. A value that is not `<provider>/<model>` is refused.

For the second review and `CHECKER_VENDOR`, the family of `opencode-frontier` is the provider word of `OPENCODE_MODEL` (`anthropic`, `openai`, ...). With `OPENCODE_MODEL` empty, `validate.sh prepare` stops when `CHECKER_VENDOR` is set: the family is not known. The family is the provider word as written: through a provider that routes to other makers' models (for example `openrouter/<maker>/<model>`) it is `openrouter`, not the model's maker. Then choose `CHECKER_VENDOR` by the model's maker yourself.

`.opencode/agents/` now belongs to the factory: `make ai-tools-local` stops (exit 2) when that folder holds an agent it did not write. Move your own agents to `~/.config/opencode/agents/`.

All the files are made on each machine and never committed (`.opencode/` and `opencode.json` are in `.gitignore`; `.opencode/agents/` is named on its own line, because in local mode the agents name the local models). They hold no key.

## Settings that keep data in

`opencode.json` sets `"share": "disabled"` (no session can be shared) and `"autoupdate": false` (no update is downloaded). OpenCode 1.18.35 takes a misspelled setting without a word, so the tests check these exact names.

What these settings do not turn off (found in the probe of OpenCode 1.18.35; network traffic was not watched):

- OpenCode fetches its model list at start and every hour. Only the variable `OPENCODE_DISABLE_MODELS_FETCH` turns that off.
- With a plugin in the project, OpenCode installs its plugin package into `.opencode/` (ignored by git).
- Your own skills in `~/.claude/skills/` show up in every OpenCode project. The variable `OPENCODE_DISABLE_CLAUDE_CODE_SKILLS` is meant to stop that (not tried).

## The checkers

OpenCode reads the `/validate` skill in `.claude/skills/` (and `.agents/skills/`; the two copies are the same text). Its section `In OpenCode` says: start the checkers of the `run:` line with the task tool, as the agents `spec-checker`, `security-checker`, `test-checker` and `architecture-checker`; write each answer with the write tool; run each `ask:` line with `validate.sh ask` in the session.

Each checker agent is `mode: subagent` with a permission block that denies `edit`, `bash`, `webfetch` and `task`. In the probe, a sub-agent with that block was offered only `glob`, `grep`, `read` and `skill`, and every write it tried failed; nothing was written. `edit: deny` alone was not enough: with `bash` allowed, the agent wrote a file through the shell. Seen with a scripted stand-in model; how a real model uses these agents is not verified yet.

## The guard

What works: before a command, a write or a read, the guard is asked, and a blocked call comes back to the agent as an error with the guard's reason.

Which tools are guarded (the tool names of OpenCode 1.18.35):

- `bash`: judged as a command. When the call names a folder to run in (`workdir`), the guard judges the command from that folder. Covered by tests with hand-made input; in a real session: not verified.
- `write`, `edit`: judged as a write to `filePath`.
- `apply_patch`: every file named in the patch (`Add File`, `Update File`, `Delete File`, `Move to`) is judged as a write. A patch that names no file is blocked.
- `read`: judged as a read.
- `glob`, `grep`, `webfetch`, `websearch`, `todowrite`, `skill`, `question`, `task`: neither write, run a command nor read a file, so they are not judged. A sub-agent started by `task` runs its own tool calls, which pass the plugin too (not verified).
- **Any other tool is not guarded**, for example a tool added by a plugin or by an MCP server.

The plugin fails closed: if `hook.sh` cannot run, does not answer within 30 seconds or exits with anything but 0 or 2, the call is blocked with a message. A guard that crashes behind `hook.sh` blocks the call too: `hook.sh` then answers with exit code 2. The plugin looks for `hook.sh` in the worktree root OpenCode gives it, so a start in a subfolder still works.

## What is not here, and why

- **No stop loop.** OpenCode has no stop hook. A plugin can see that a session went idle. Under `opencode run`, a message sent from there is saved but never answered: `run` ends at the first idle. Under `opencode serve` the message did reach the model in the probe; the TUI was not tried. After a session, run `make check` yourself.
- **No lint warning after an edit, no start record.** Not tried.

Give the message on standard input, not as an argument: `opencode run --format json --auto < message.txt`. With a message argument that holds a word starting with a dash, `opencode run` hung in every run of our trial.

The smoke test of `opencode` gives the session a new home folder, and from your shell only `LOCAL_API_KEY` and what a program needs to start. The smoke test of `opencode-frontier` does the same with only the key variable of the provider of `OPENCODE_MODEL`; another provider stops it with one line. It is billed to that provider's account.
