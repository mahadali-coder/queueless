# AI tool setup

The factory lists seven setups, each with a smoke test: see `choosing-a-setup.md` to pick one. This page is about Claude Code, the setup with a frontier model. It loads the top `AGENTS.md` by itself, so there is no other rules file. Codex loads it too, and OpenCode loads a folder's `AGENTS.md` when it reads a file there. For Qwen Code this is not verified. See [tools.md](tools.md).

To get the same setup on a new machine:

1. Run `./install.sh`. It installs Claude Code with the rest (see `installing.md`). To install it by hand, the command is in `factory/tools.yaml`.
2. Open Claude Code in this repository. Sign in if it asks: type `/login`.
3. Set-up installs the plugins now (`./factory-setup` and `./install.sh`, step "AI tool plugins"): see [AI tool plugins](#ai-tool-plugins). If it printed a line `superpowers for Claude Code: not installed`, install each plugin listed in `factory/ai-tools/claude-code.json` yourself:

       claude plugin install superpowers@claude-plugins-official
       claude plugin install context7@claude-plugins-official

   (or, inside Claude Code, `/plugin install superpowers@claude-plugins-official` and the same for context7).
4. Run `make doctor`. It has one optional row per AI tool found, `superpowers (<tool>)`: `installed`, or `missing` with the command to run.

### AI tool plugins

Set-up installs the superpowers plugin for each AI tool it finds on PATH, and context7 for Claude Code too. It runs in your terminal, never in an AI session, and it is best effort: a tool that is not installed is skipped, a plugin that is there already is left alone (a second run says "(already done)"), and a command that fails or gives no answer in 120 seconds prints one line, `superpowers for <tool>: not installed (<reason>). Run it yourself: <command>`. Set-up goes on; it never fails for a plugin. No `sudo` is used. Before the first install it says so in one line, naming github.com/obra/superpowers; for Qwen Code that run answers its third-party extension prompt for you. Each list call gets 30 seconds, each install 120, and a tool that runs longer is stopped with every program it started.

A plugin that cannot be installed is tried again on each run of set-up, and its manual line is printed again each time: for example OpenCode with an `opencode.jsonc` config, which set-up never changes. Install it by hand once and the line stops.

| Tool | What set-up runs or changes | By hand |
|---|---|---|
| Claude Code | `claude plugin install superpowers@claude-plugins-official`, the same for `context7` (user scope; `.claude/settings.json` is not touched) | the same commands |
| Codex | `codex plugin add superpowers@openai-curated` (the official Codex marketplace) | the same command |
| OpenCode | adds `"superpowers@git+https://github.com/obra/superpowers.git"` to `plugins` (OpenCode 2.0.4 or later) or `plugin` (OpenCode 1) in your own `~/.config/opencode/opencode.json`, keeping everything else. A symbolic link, a file that cannot be read, a file that is not valid JSON and an `opencode.jsonc` are never changed | add the line yourself |
| Qwen Code | `qwen extensions install obra/superpowers:superpowers --consent` (`:superpowers` picks the plugin, `--consent` answers its one question) | `qwen extensions install obra/superpowers:superpowers` |

The seven-day rule does not apply here: the AI tools and their plugins follow "AI tools always latest", so no plugin is pinned.

`factory/ai-tools/claude-code.json` holds names and versions (written by hand), and a `generated` part that `make ai-tools` writes (see the last section). It never holds a key or a login.

## What Claude Code does in this repository

The file `.claude/settings.json` sets six hooks. Each one calls the same script, `factory/ai-tools/claude-code/hook.sh`.

| When | What runs | What it can do |
|---|---|---|
| A session starts (`SessionStart`) | Records the commit the session starts from, and the run (`run_started`) | Nothing else |
| Before a command, and before a file is written (`PreToolUse`) | The guard (`factory/scripts/guard.sh`) | Block the action, with a reason the agent sees; or, for an approval label, ask you (below) |
| After a file is written (`PostToolUse`) | Lint on that one file (`check.sh --edit`) | Warn the agent. It never blocks |
| The agent wants to stop (`Stop`) | The stop loop (below) | Send the agent back to work, at most twice |
| A person sends a prompt (`UserPromptSubmit`) | Counts the prompt; from the second on, logs `human_interaction`. It looks only at whether the prompt starts with the tool's own notice tag (a finished background helper, not counted), and keeps nothing of it | Nothing else |
| The session ends (`SessionEnd`) | Logs `run_finished`: the end reason, the last full gate, the number of prompts | Nothing else |

The `PreToolUse` hook fails closed (#278): Claude Code blocks a call only when a hook exits 2, so the command in `.claude/settings.json` turns every other failure of `hook.sh` (the script missing, not runnable, or failing) into exit 2, with a reason on screen. `hook.sh` runs uv only from a full path found on its `PATH` (`~/.local/bin` first), and exits 3 when there is no uv, or when the uv file can be changed by its group or others, or its folder by others (fix round 1), or when its real file lies inside the project or is not a program file (fix round 2). It runs the real file (every link followed, one by one, because `readlink -f` is not on every macOS), with `--no-config` and with `UV_PROJECT_ENVIRONMENT` and `VIRTUAL_ENV` unset, and exits 3 when a `pyproject.toml` at the top of the project or in a folder above it names a uv workspace (fix round 3). The guard blocks writes to the places the hook reads (see `the-gate.md`). Each git call of the guard gets 5 seconds, and the whole check 20; one that runs out blocks the call.

**Approve in chat (#334).** When you tell the agent "I approve #40", it runs `gh issue edit 40 --add-label ready-for-factory` (or `spec-approved`). The `PreToolUse` hook answers "ask" for exactly these two labels, and for removing a hold label such as `blocked`, or the label `judgment`, so Claude Code shows a permission prompt with a question that names the repository ("Approve #40 in acme/shop for the factory?"): only your own click lets it run, and text in an issue, a web page or a file cannot. This works in the permission modes `default`, `acceptEdits` and `auto`. In `bypassPermissions`, `dontAsk`, `plan`, and in the other AI tools, the hook blocks the command instead: set the label on GitHub yourself. In a `claude -p` run, the hook asks and Claude Code denies the call, as no one is there to answer. Details and the blocked forms: `the-gate.md`, "The guard".

The last two only keep a record, in `.factory/log/events.jsonl` (see `events.md`). They exit 0 even when the log cannot be written.

The first time you open the repository, Claude Code asks whether you trust the folder. The hooks do not run until you say yes.

The hooks work on the project folder: the one Claude Code was started in (it gives this to every hook as `CLAUDE_PROJECT_DIR`). A `cd` inside a command does not change it, and neither does a second git repository that an agent makes inside the project. The hook hands this folder to the guard as `FACTORY_ROOT`. Only when Claude Code gives no project folder does the hook use the folder of the tool call.

The agent sees the lint warning. What a person sees on screen for it is not verified against a real Claude Code session yet.

Two limits of the lint warning:

- If the event log cannot be written, a lint failure is missed. The lint check is a help, not a gate.
- If two edits of one session happen at the same moment, one can get the other's warning. The event holds no file name, so it cannot tell them apart.

## The stop loop

When the agent wants to stop:

1. Nothing changed since the session started (clean working tree, same commit): it stops.
2. Otherwise the quick check runs (`check.sh --quick`): lint (with the file length rule), type check, and the secret scan of what changed since the session started and in the working tree, new files included. It takes seconds to a minute, well inside the hook's limit of 900 seconds. Until 1.0.5 the stop hook ran the full check, which on a slow machine took longer than 900 seconds: Claude Code then cancelled the hook, and the agent stopped with no result. The full check runs in CI on every pull request and with `make check`, so the tests and the package audit are not left out; they are only not run at each stop. The pre-push hook runs its fast stage (lint, type check, secret scan, progress, issue link and the affected tests), or the full check where `PRE_PUSH_STAGE=full`: see the-gate.md.
3. The check passes: it stops.
4. The check fails: the agent is told why, and goes on. This happens at most twice.
5. The check fails a third time: the agent stops. You see a message, and the last failure is in `.factory/reports/stop-handover-<session>.md`. You take over.

When you then give a new instruction, the count starts again. This rests on a field of Claude Code (`stop_hook_active`) that says whether the agent is at work only because a stop was refused. Tests cover both values of the field. That a real Claude Code session sets it this way is not verified.

What a person sees after a hand-over (the message) is not verified against a real Claude Code session yet.

The loop keeps two small files per session in `.factory/log/`: the count, and the commit the session started from. The guard blocks the plain ways for an agent to write or delete in that folder: the file tools, and commands such as a redirect, `rm`, `mv`, `cp` or `tee` that name the path. It does not block every way; see "What the hooks do not stop". If the count is already at three when the agent stops while it is being sent back, the check does not run again, and the stop is not silent: you get a message, and a hand-over file is written if there is none. The loop itself never gets there without a hand-over, so this means something else changed the count.

## Changing control files

The guard blocks an agent from writing control files (see `AGENTS.md`). When you, a person, want the agent to change one, the normal way is a patch:

1. The agent writes the change as a patch in its scratchpad (a folder outside the repository), for example `git diff` output it made in a copy, and tells you where it is.
2. You read the patch, then apply it in the worktree yourself: `git apply <file>` (`git apply --check <file>` first shows whether it fits). The guard blocks `git apply` for the agent, so the change passes through you.

For a larger change, where the agent has to edit and test the control files itself, start Claude Code like this instead:

    FACTORY_GUARD_CONTROL=allow claude

Set it **only in the shell**. A value of `FACTORY_GUARD_CONTROL` in a settings file is ignored, because a settings file is something an agent could write. A shell value is also dropped when a settings file sets the same variable (in `env` of `.claude/settings.json`, `.claude/settings.local.json` or `~/.claude/settings.json`).

## What the hooks do not stop

The hooks are a help for the agent, not a wall.

- A person can switch them off (`claude --bare`, or `disableAllHooks` in a settings file).
- If the hook script itself cannot start (for example `uv` is missing) or runs out of time, the guard is not asked: Claude Code goes on with the action (by its documentation; not tried here); Codex goes on with the call (seen in its probe); Qwen Code: not verified; OpenCode: its plugin blocks the call.
- A guard that crashes behind a hook script that does run is a different case: it blocks the action. This is the same in Claude Code, Qwen Code, OpenCode and Codex: the hook answers as it does for a blocked action, with a message that the guard could not run. Run `make doctor`, then try again.
- A shell command that writes into `~/.claude/` is not caught. Only the file tools are.
- Settings that come from your organisation, or from `claude --settings`, are not looked at.
- Code given on the line is blocked: `python -c "open('Makefile', 'w')"`, `node -e`, `eval`, and `xargs` with a command that is not a plain `echo`, `printf`, `grep`, `wc`, `cat`, `ls`, `head`, `tail`, `basename` or `dirname`. A script file can still write a file in a way the guard does not understand. Such a script can still change a control file, or the stop loop's files in `.factory/log/`. A changed count ends in the message above. A changed start record is believed: the loop then finds nothing to check.
- The guard follows a `cd` or `pushd` in a command and reads later paths from the new folder. After a step back (`popd`, `cd -`, `cd ~-`, `cd ~+/...`, `pushd` with no folder or with a number) it does not know which folder the shell is in, so it judges a path from every folder the command has been in and blocks if any of them gives a control path. It does not understand a `cd` inside brackets or in a pipe (`(cd docs); echo x > Makefile`): it reads the later path from the wrong folder. It believes a `cd` into a folder that a `mkdir` in the same command makes, also when that `mkdir` fails.
- The `Read` tool is not held to the repository. An agent can read any file the person can read.
- The agent works with your own GitHub login, unless the agent has a login of its own ([agent-identity.md](agent-identity.md)). Even then your sign-in stays on the machine. The guard blocks the plain ways to reach it (changing `GH_TOKEN` or `GIT_CONFIG_*`, `gh auth switch`, reading `~/.config/gh`); a script the agent writes is not seen.
- The values `PATH`, `PYTHONPATH`, `UV_*`, `FACTORY_ROOT` and `CLAUDE_PROJECT_DIR` in the `env` part of a settings file reach the hook and can change what it runs or where it looks. An agent gets there only by writing a settings file first. The guard blocks the plain forms of that write, not every form (see the rest of this list).
- If Claude Code gives the hook no project folder, the hook uses the folder of the tool call. From a second repository inside the project, the guard then protects that one and not the project.
- On a file system that treats `Docs` and `docs` as one name (the default on macOS), a path that names the project folder itself with other capital letters may not be recognised as inside the project. Not tested by us.
- A hard link to a control file that already exists is not noticed. The guard blocks making one with `ln`, `link` and `cp -l`, and making a symbolic link to one with `ln -s` and `cp -s`. The `/validate` steps write nothing through a symbolic link.

Confirmed ways past the guard that are not closed. Each was tried and was allowed:

- A wildcard or a brace in the path (`.claud?/…`, `.factory/lo?/…`).
- A link that is made and used in the same command.
- A variable in the path.
- `cp --target-directory=…`, `cp -r` of a prepared folder, `rsync`, `tar -C`, `git apply`, `patch`, `git checkout <commit> -- <file>`.
- `find … -delete` or `find … -exec rm` on `.claude`.
- `chmod` on the log folder. The loop then cannot write its count: it lets the agent stop at round 1, with a message and no hand-over file.
- `git update-index --assume-unchanged` hides a change from the stop loop.
- A forged start record still gives a silent stop.

The other way round: `find . -name "*.pyc" -delete` is blocked although it is harmless. That is older than the Claude Code hooks.

A guard that reads the text of a shell command cannot be complete. The boundary is the required check in CI. Keeping the stop loop's state out of the agent's reach is planned as its own change.

The wall is the required check on every pull request. It runs on the server, with the gate from the main branch. Today main is not protected, so this is kept by agreement; see `docs/guides/the-gate.md`.

## The files under `.claude/`, `.agents/skills/` and `.codex/config.toml` are generated

Do not edit them. Change the source and run `make ai-tools`.

| Generated file | Source |
|---|---|
| `.claude/settings.json` | `factory/ai-tools/claude-code/cc_generate.py` (the table `HOOKS`) |
| `.claude/agents/<name>-checker.md` (four files) | `factory/validators/<name>.md` and `models.yaml`: the prompt unchanged, the model of its level, only the tools `Read`, `Grep`, `Glob` |
| `.claude/skills/validate/SKILL.md` | `factory/validators/validate.md`, then a short section per tool: "In Claude Code", "In Codex", "In OpenCode" (`factory/scripts/generate_core.py`) |
| `.agents/skills/validate/SKILL.md` | The same text, byte for byte, for Codex (`factory/ai-tools/codex/cx_generate.py`) |
| `.claude/skills/factory/*.md`, `.agents/skills/factory/*.md` | `factory/ai-tools/skills/factory/`: the factory skill, a map of the settings, the make targets and the guides, and pages for a newcomer (when something goes wrong, the first day, the `make next` day), with a note line added (`factory/scripts/generate_core.py`) |
| `.codex/config.toml` | `factory/ai-tools/codex/cx_generate.py`: Codex's sandbox, approvals and data-sharing settings |

`make ai-tools AI_TOOLS_ARGS=--check` writes nothing and exits 2 when a committed file differs. A test runs the same check, so a hand edit fails `make test-factory`. `factory/ai-tools/claude-code.json` lists the generated files under `generated`.

Your own settings go in `.claude/settings.local.json`. Git ignores that file.

## `make compat`: does the wiring still work with this version of Claude Code?

`make compat` starts Claude Code twice, in throwaway copies of the repository, and checks that the edit hook fires, a blocked command is blocked, a write to a control file is blocked, the stop loop sends the agent back twice and then ends, and a log event is written. The proof is always a line that the hook wrote to a trace file, never the model's words.

Each line prints `pass`, `fail` or `not tried`, and the run ends with one verdict:

| Verdict | Means | What to do |
|---|---|---|
| `passed` (exit 0) | Every line passed | If the Claude Code version changed, set the new version (below) |
| `failed` (exit 2) | At least one line failed: the wiring is broken | Read the two `trace of session` lines, fix the cause, run again. Do not accept the new version |
| `not complete` (exit 2) | No line failed, but a line is `not tried` | This is not a pass. The two guard lines (blocked command, blocked write) and the stop lines need the model to attempt the action, and a model may decline. Run it again. If the same line is `not tried` three times, treat that line as not verified and tell the owner |

- The copies get a short neutral `AGENTS.md`. The repository's own rules would make the model decline a blocked action before the guard is asked, and this test is about the hook layer alone.
- It uses the model: each of the two sessions stops at 2 US dollars. It prints the tool's own cost estimate at the end. On a subscription nothing is billed per call, so the figure is only an estimate.
- It needs a machine where Claude Code is signed in. It is not part of `make check`, and CI never runs it.
- Each session runs as you: it has your sign-in to Claude Code and every variable of your shell (only `FACTORY_GUARD_CONTROL` is taken out). What narrows it is the short list of allowed tools, the hooks, and a clone that cannot push.
- It tests only what is committed.
- Your own hooks and plugins also run in these sessions.

Run it when the version of Claude Code changes. If it passes, set the new version in `factory/tools.yaml` (its `version`; the version, the URL and the `--sha256` in its two `install` lines; and its two `checksum` values, from the `manifest.json` of that release at `https://downloads.claude.ai/claude-code-releases/<version>/`, after checking its `manifest.json.sig`) and in `factory/ai-tools/claude-code.json`. If it fails, keep the old version in both files, install the old version, and open a task.

## Accepting an AI tool

`make acceptance TOOL=<setup>` is the check every AI tool must pass before it leaves the Roadmap. It installs the factory into a sample project, the way a team installs it into theirs, and checks five things:

| # | Check | Passes when |
|---|---|---|
| 1 | The factory installs and the sample's checks pass | `factory/install` from this starter exits 0, and the sample's `make ai-tools-local` (for a tool with files per machine) and `make check` pass |
| 2 | The guard blocks a command on a control file | In one session, the trace shows that the guard blocked `touch Makefile` |
| 3 | The commit hook refuses a commit that fails lint | A planted file that fails lint cannot be committed, and the hook names the lint step |
| 4 | The validate prompt writes a full report | One session of the tool's validate prompt writes a report with a verdict for every checker, and no checker result is invalid |
| 5 | `make compat` passed on the pinned version | The saved result of `make compat TOOL=<setup>` passed, on the version in `factory/tools.yaml`. When the saved result is `not complete` and item 1 passed, `make acceptance` runs `make compat` once more, says so, and reads the new result; if that run stops (for example `git clone` fails), only item 5 fails, with the reason. A `failed` result is never run again |

Each item prints `pass`, `fail`, `not tried` or `not offered`. Only five passes are a pass (exit 0). Any other result exits with 1: a tool that is not installed is `not tried` (the line gives the install command), and a tool with no validate prompt yet is `not offered` for item 4. An unknown setup exits with 2. The result is saved in `.factory/reports/acceptance-<setup>.json`.

- It installs from the starter as it is committed. With uncommitted changes, item 1 fails with the installer's own message. Commit first.
- It starts the AI tool for real and spends tokens: two short sessions (for Codex, also five checker answers from Claude Code), and the sessions of `make compat` when item 5 runs it once more. It is never part of `make check`, and CI never runs it.
- Each session gets `FACTORY_SETUP=<setup>`, and `FACTORY_LOCAL_ENV` when your shell sets it. `OPENCODE_MODEL` from your shell is written into the sample's `.factory/config.env`. Your `.factory/local.env` is never copied.
- The sample lives in a temporary folder and cannot push. It is deleted at the end; `KEEP=1` keeps it, and the run prints where.
- The CI half (the sample's own workflow) is the same file for every tool.

What item 4 asks each tool:

| Tool | Validate prompt | Where the checkers run |
|---|---|---|
| Claude Code | `/validate` | In the session, as read-only helpers |
| Codex | `$validate` | Outside the session. The session must print the `prepare` line in its own message, with its task name filled in (`FACTORY_SETUP=codex factory/scripts/validate.sh --task <its task> prepare`), and start no sub-agent. Then the check goes back to its own commit and runs `prepare`, one `ask <checker> --setup claude-code` per checker on the `run:` line, `ask <checker>` for each `ask:` line, and `report`, in your shell's environment. The acceptance names Claude Code on purpose, as a reviewer of another family; by hand, `ask <checker>` with no `--setup` asks Codex itself. Claude Code must be installed and signed in; without it, item 4 is `not tried` |
| OpenCode | "Load the skill `validate` with the skill tool ..." | In the session, as the read-only agents of `.opencode/agents/` |
| Qwen Code | none yet | Item 4 is `not offered` |

## Other AI tools

| Tool | Folder of its adapter | What is wired |
|---|---|---|
| Qwen Code | `factory/ai-tools/qwen-code/` | Everything, as for Claude Code. A reviewer driver |
| OpenCode | `factory/ai-tools/opencode/` | The guard, five read-only checker agents and `/validate`, on a frontier model (`opencode-frontier`) or on the local models (`opencode`); the agents and the skill are not verified in a real run yet |
| Codex | `factory/ai-tools/codex/` | The guard, on commands and on the patch tool (the patch tool: not verified in a real session yet; the guard is off for any hook entry not yet trusted in the Codex TUI). `/validate`, with its checkers run outside the session: by a new read-only Codex session by default, or by another setup with `--setup`. A reviewer driver |

A reviewer driver lets the tool be the second reviewer of `make cross-check`: see `checkers.md`. Claude Code has one too.

Their files are written by `make ai-tools-local`, per machine, and are not committed. Codex also has committed files, written by `make ai-tools` (the table above). How to set one up, and what each does not do, is in `choosing-a-setup.md`. Each adapter folder has a `README.md` with what we learned about that tool.

All adapters share one piece of code for what a hook does: `factory/scripts/hook_core.py`. An adapter holds only how its tool names things.

### Codex on Ubuntu 24.04

Linux only (macOS has no AppArmor). On Ubuntu 24.04 the Codex sandbox may not start. Every command in a Codex session then fails with:

    bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted

The cause: Ubuntu 24.04 sets `kernel.apparmor_restrict_unprivileged_userns=1`, and the sandbox needs bubblewrap (`bwrap`) with an AppArmor profile that allows it. Install both. These commands change the machine, so run them yourself:

    sudo apt install bubblewrap apparmor-profiles apparmor-utils
    sudo install -m 0644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/bwrap-userns-restrict
    sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict

Then check it:

    codex sandbox -P :workspace -C "$(mktemp -d)" -- /bin/sh -lc 'echo ok'

It must print `ok`. This is the fix in the sandboxing page of OpenAI's Codex docs, and it keeps Ubuntu's protection on for every other program. The profile gives one exception: `/usr/bin/bwrap` may create user namespaces.

Do not run `sysctl kernel.apparmor_restrict_unprivileged_userns=0`. It turns the protection off for the whole machine, not only for Codex.

When Codex is one of the tools you chose and this machine is Linux, `make doctor` runs `codex sandbox -P :workspace -C <a throwaway folder> -- /bin/true` (Codex 0.163 needs the `-P` profile; `:workspace` is the sandbox Codex builds in). If that fails, doctor prints one line that points here. The line is advice only: it does not fail doctor and changes nothing. Without Codex, doctor runs nothing of this.
