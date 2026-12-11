# Troubleshooting

Common problems, the line you see, and the fix. Lessons that do not fit here are in [notes/gotchas.md](../notes/gotchas.md). Start with `make doctor`: it checks every tool and names the fix.

## Install and tools

| What you see | Fix |
|---|---|
| `make doctor` says the browser cannot start | Run `./install.sh` again and say yes to the system packages, or run the command it showed yourself. See [installing.md](installing.md) |
| `Failed to start forks worker` with `Cannot read properties of undefined (reading 'bind')` in undici | Your Node.js is not one the frontend runs on (an odd line such as 23, or 22 before 22.22.2). Run `make doctor`: it names the Node.js found and how to change it. See "Which Node.js" in [installing.md](installing.md) |
| `ERR_PNPM_CANNOT_MANAGE_NODE` | Your pnpm was not installed by `make setup`. Install Node.js 26 yourself (22.22.2 or later in 22, or 24.15 or later in 24, works too), or remove that pnpm and run `make setup`. See [installing.md](installing.md) |
| `node: error while loading shared libraries: libatomic.so.1` | Node.js 26 on a Linux without the library `libatomic1` (an empty Ubuntu 24.04, a slim container). Run `./install.sh`, which installs it with the other system tools, or install it yourself: `sudo apt-get install -y libatomic1` (Fedora: `sudo dnf install -y libatomic`; openSUSE: `sudo zypper install -y libatomic1`; Arch: `sudo pacman -S --needed gcc-libs`; Alpine: `sudo apk add libatomic`) |
| `fatal: Remote branch  not found` (two spaces) from the README's clone lines | `TAG` is empty: `gh release view` found no release. Run `gh auth status` (signed in?), check that you can open the starter on GitHub and that the network works, then paste the lines again. See [setup.md](setup.md), "Start from the latest release" |
| `Replace it? [y/n, Enter = y]` from the installer | A tool is there at a version the factory does not accept. Press Enter or answer `y` to replace it |
| `claude-code: the pinned download does not cover this machine` (Claude Code) | The factory pins Claude Code's release binary for x64 and arm64, on macOS and on Linux with glibc. On a musl Linux (Alpine) or another processor, install it with Anthropic's installer as https://code.claude.com/docs/en/troubleshoot-install says, then run `./install.sh` again |
| `npm error EEXIST` on `~/.local/bin/claude` | An older factory updated Claude Code with npm over Anthropic's installer. Run `./install.sh` again: it now updates that Claude Code with its own `claude install latest`. See [installing.md](installing.md) |
| `codex`, `claude` or `opencode`: `command not found` in a new terminal after `./install.sh` | They are in `~/.local/bin`, and your shell does not look there. Since 1.0.13 the installer adds `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` (zsh) or `~/.bashrc` (bash; on macOS also `~/.bash_profile`): run `./install.sh` again, then open a new terminal. For another shell (fish and so on) the installer changes no file: put `~/.local/bin` on its PATH yourself (fish: `fish_add_path ~/.local/bin`). See step 6 in [installing.md](installing.md) |
| `pnpm` is not found in a new terminal after `./install.sh` | Before 1.0.11 pnpm's installer wrote its PATH lines to `~/.bashrc` on every system. On zsh (macOS) add them to `~/.zshrc`: `export PNPM_HOME="$HOME/.local/share/pnpm"` and `export PATH="$PNPM_HOME:$PATH"` |
| Every command in a Codex session fails with `bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted` | The Codex sandbox on Ubuntu 24.04 needs bubblewrap and an AppArmor profile. See "Codex on Ubuntu 24.04" in [ai-tool-setup.md](ai-tool-setup.md) |
| A version in `factory/tools.yaml` is read wrong (`3.10` becomes `3.1`) | Put the version in quotes |

## Running the product

| What you see | Fix |
|---|---|
| `dev: port 8000 is taken. Stop what uses it, or choose another: make dev API_PORT=<port>` | Stop the other program, or choose other ports: `make dev API_PORT=8100 WEB_PORT=3100` |

## Commits, pushes and the gate

| What you see | Fix |
|---|---|
| `commit <id> has no Step line. End the commit message with: Step: P<phase>-S<step>` | Where `STEP_RECORD=on`, every commit ends with a `Step:` line. Amend the commit message. See [recording-progress.md](recording-progress.md) |
| `step <ID> has no entry: add progress/steps/<ID>.md ...` | Add the step file `progress/steps/<ID>.md` (copy the block of `progress/PROGRESS.md`) |
| `changelog: ...` in the full gate | Where `CHANGELOG_RECORD=on`, a product change needs a new file `changelog.d/<issue>-<short-name>.md` with one line that starts with `- `. See [code-skeleton.md](code-skeleton.md), "The changelog rule" |
| `factory changelog: ...` | A change to a file the installer copies needs a file in `factory/changelog.d/`. See [upgrade.md](upgrade.md) |
| `warning: issue_link: no issue number (#n) in the branch name ...` | Name the branch `<issue number>-<short name>`, or write `Closes #<n>` in the pull request. See [issues-and-board.md](issues-and-board.md) |
| `cannot find 'origin/main' in this repository` | A base given with `--base` or `CHECK_BASE` that git does not know, or a `BASE_REF` that is misspelt, never fetched or names a remote that is not there. Run `git fetch origin`, or once with an empty base: `CHECK_BASE= make check`. Before the first push (`origin` is there and holds no ref yet) the gate does not fail on `BASE_REF`: it prints `note: origin/main is not here yet` and checks the whole history. See [the-gate.md](the-gate.md) |
| `Warning: the package audit found ... published after this starter release` at set-up's first push | A security advisory came out after the starter release you started from (issue #440). Set-up opened an issue in your project that lists each advisory and package and pushed anyway; this happens only at set-up's first push. Every later `make check`, push hook and CI run still fails on `dep_audit` until you act: update the package to a fixed version, or have a person accept the advisory with a reason and an `ignoreUntil` date in `factory/osv-scanner.toml` (a control file). Then close the issue. Set-up's summary starts with "Set up, but CI is red" until then |
| `Stopped: the gate did not pass, so nothing was pushed` at set-up's first push | Run `make check` to see what failed. A package audit failure stops here when another step failed too, or a result line could not be read; fix it, then run `./factory-setup` again |
| `Stopped: the gate failed only on the package audit, and nothing was pushed: <reason>` at set-up's first push | Set-up did not go past the audit, for the reason it names: a kept history (`--keep-history`), an advisory older than the starter release, a starter commit it cannot show (record unreadable, or the starter repository not reachable), a commit of your own after set-up's first commit, a starter that has made a newer release since your clone, release files that differ from the starter commit's, or a scan it cannot read. Fix or accept the advisory first, as above (or, for a starter it could not reach, check the connection), then run `./factory-setup` again |
| A pull request that changes `factory/scripts/` or `factory/pyproject.toml` is judged by the old rules in CI | CI always uses the gate scripts from `main`. The change takes effect after it is merged |

Never skip a hook or weaken a check to get past one of these. Fix the cause.

## CI and the runner

| What you see | Fix |
|---|---|
| A job waits and never starts | No runner is online, or `CI_RUNNER` names a label no runner has. See [ci-runner.md](ci-runner.md) |
| `permission denied while trying to connect to the docker API` | The runner's user may not use Docker. See "If something fails" in [ci-runner.md](ci-runner.md) |
| Downloads inside a job end in `Connection timed out` | The network's packet size. See "Packet size" in [ci-runner.md](ci-runner.md) |
| The release job fails because `gh` is missing | Install `gh` on your runner, or make the release by hand. See [releasing.md](releasing.md) |
