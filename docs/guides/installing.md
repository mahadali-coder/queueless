# Installing on one machine

One command sets up one machine to work in this repository:

    ./install.sh

This page says what it does, what it asks, and how to undo it. It sets up **one machine**: `./install.sh` sets up a machine. `./factory-setup` sets up a project (it runs the installer when the tools are missing): see `setup.md`. The installer does not put the factory into another repository: for that, see `installing-into-a-repo.md`.

## What it does, in order

1. **System tools.** `git`, `make`, `bash`, `curl`, `gh` and, on Linux, the library `libatomic1`, which Node.js 26 needs to start (an empty Ubuntu 24.04 lacks it; Node.js stops with `error while loading shared libraries: libatomic.so.1`). It is required on every Linux, whichever Node.js line you use. Without `apt-get`, the line shown fits the package manager found: `dnf`, `zypper`, `pacman` (Arch: part of `gcc-libs`) or `apk`. Every one that is missing or too old is shown in one list, with the commands that will run. Then one question: `Install these with sudo? [y/n, Enter = n]`. On yes, the commands run and `sudo` asks for your password. On no, nothing runs: the list stays on screen and the installer stops (no start file is changed either; see step 6).
2. **The tools of the factory.** Python, pnpm, Node and the two scanners. They go into your home folder. No `sudo`. This is the code of `make setup`. `install.sh` itself gets `uv` before anything else, when it is missing. In this step `.env` is made from `.env.example` when there is none, with `OTEL_EXPORTER_OTLP_ENDPOINT` left empty (that address works only inside Docker), and the git hooks are switched on. An `.env` you have is never changed. pnpm's installer adds its PATH lines to the start file of your own shell (`$SHELL`: `~/.zshrc` for zsh, the default on macOS; `~/.bashrc` for bash); with no shell set, or one it does not know, the system's default (zsh on macOS, bash on Linux). When a tool is there at a version the factory does not accept (older, or another than the one it pins), the installer asks: `Replace it? [y/n, Enter = y]`. Enter replaces it: set-up cannot go on without it.
3. **The AI tool of the setup you chose.** One tool, into your home folder. No question when it is missing: choosing the setup is the consent. (At a wrong version: `Replace it? [y/n, Enter = y]`.) No other AI tool is installed. **The AI tools come at their newest release** (Codex, Claude Code and OpenCode: an exception to the seven-day rule, for these three tools only). The version in `factory/tools.yaml` is the lowest one the factory accepts (`version_rule: minimum`): a tool that is there already at that version or newer is not changed. Codex and OpenCode are installed with npm (`@openai/codex@latest`, `opencode-ai@latest`) into `~/.local/bin`. Claude Code is installed with Anthropic's own installer: the installer downloads the release binary of Claude Code 2.1.309, checks it against the SHA-256 pinned in `factory/tools.yaml` (taken from Anthropic's signed release manifest), runs its own `install latest`, which fetches the newest release, checks it, and makes `~/.local/bin/claude` as Anthropic's installer does, and deletes the download. No installer script is piped to a shell. For x64 and arm64 processors, on macOS and on Linux with glibc; on a musl Linux (Alpine) or another processor the line says it does not cover the machine, and the last lines point to Anthropic's installer (see "Claude Code" in [troubleshooting.md](troubleshooting.md)). The line runs in `( )` and needs the project folder, so you can paste it there, in bash or zsh, when the last lines give it to you (not in fish). A Claude Code you have already is changed only the way you installed it, so two installs never fight over `~/.local/bin/claude`: one from Anthropic's installer with its own `claude install latest`, one from npm with npm at the same prefix, one from Homebrew with `brew upgrade --cask`. One installed another way is not touched: the last lines say where it is and what to do. When an update does not give the version, the last lines give a command that does not fail the same way (the pinned download, after the npm or Homebrew copy is uninstalled). Then the AI tool plugins: superpowers for each AI tool found on PATH, and context7 for Claude Code, best effort; one that does not install is a warning with its command, never a stop (see "AI tool plugins" in [ai-tool-setup.md](ai-tool-setup.md#ai-tool-plugins)).
4. **The values of a local setup** (below). Not for `claude-code`.
5. **The files of the chosen tool.** For a local setup they are made on your machine. For `claude-code` they are committed already.
6. **`~/.local/bin` on your PATH.** The AI tools and `uv` are in `~/.local/bin`. When the terminal you ran the installer in does not look there, the installer adds one line to the start file of your shell (`$SHELL`), once, and prints it:

       export PATH="$HOME/.local/bin:$PATH"  # added by factory-starter ./install.sh (#432)

   It ends as the other lines of that file do (CRLF or LF), and no other byte of the file changes. zsh (the default on macOS): `~/.zshrc` (with `ZDOTDIR` set to another folder no file is changed, and the last lines give the line to add to `$ZDOTDIR/.zshrc`). bash: `~/.bashrc`, and on macOS also `~/.bash_profile` (Terminal starts a login shell, which reads that file); when your login bash reads `~/.bash_login` or `~/.profile` instead, no `~/.bash_profile` is made (it would hide that file) and the last lines give the line to add there. Another shell (fish and so on): no file is changed, and the last lines give the line. A start file that already has exactly `export PATH="$HOME/.local/bin:$PATH"` of your own, or uv's line `. "$HOME/.local/bin/env"`, gets nothing (another spelling of the same line is not recognised: a second line is added, which does no harm). A second run adds nothing. Nothing is changed in CI, and nothing when you answered no at the `sudo` question of step 1. The record lists each start file where this run added the line, and whether the installer made that file; a run that finds the line already there (from another project's install) records nothing, so only the install that added the line takes it out. Then open a new terminal (or run `source ~/.zshrc`): `codex --version` and `claude --version` work there. `./factory-setup` hands the installer your PATH from before it added `~/.local/bin` itself, both when it installs the missing tools and when it installs the AI tool you choose, so the same happens when set-up runs the installer.
7. **`make doctor`.** With `--check`, then `make check`: the whole gate. The first install leaves the gate out: a fresh clone holds code that `main` already tested, and your first push runs it.
8. **The last lines.** What is new on the machine, which files were written, what was skipped, and what is still for you to do, each with its command.

**The browser for the browser test.** The full check runs a browser test (Chromium, Playwright). `make setup` downloads Chromium into your home folder. On Linux, Chromium also needs system packages. `./install.sh` shows the command first (Playwright's own `install-deps chromium`), then asks once for administrator rights and runs it. As root it asks nothing. The command runs with a search path of its own: the folders of pnpm and node, then the system folders, and nothing else of yours. `make doctor` starts the browser for a moment. If it cannot start, `make doctor` tells you to run `./install.sh` again. If you said no, you can also run the command that was shown yourself. This was tried as a normal user on an empty Ubuntu 24.04, and as root in CI. On macOS the installer runs no system command for the browser. This was not tried.

**Which Node.js.** `make setup` installs exactly Node.js 26.13.1 (`pnpm env use --global 26.13.1`), of the LTS line 26 (supported until April 2029). That is the Node.js the starter is tested on: CI installs it with `make setup`, and the frontend image is the same version (`node:26-slim`, pinned by digest in `deploy/frontend.Dockerfile` and `factory/tools.yaml`). A newer 26 comes with a starter release, at least seven days after Node.js published it. On your machine, the factory also accepts any Node.js the locked frontend packages run on, and keeps one that is already there: `^22.22.2 || ^24.15.0 || ^26.0.0` (`factory/tools.yaml`, the same as `engines.node` in `frontend/package.json`; a factory test checks it against every package of `frontend/pnpm-lock.yaml`). Odd lines (23, 25, 27) are refused even when their number is higher, and a new even line (28) is accepted only from the release that adds it: Node 23.5 lacks `zlib.createZstdDecompress`, which undici needs, and the frontend tests would fail at the first push. When the `node` found first comes from Homebrew or nvm, `make doctor` and the last lines of the installer say how to change that one (Homebrew has no `node@26`: `brew upgrade node`, or `brew install node`, then check that `node --version` shows v26, and if it shows another line use the Node.js of `make setup`; `nvm install 26 && nvm alias default 26`), or to put the Node.js of `make setup` (`~/.local/share/pnpm`) before it.

**Node.js needs the pnpm of `make setup`.** Node.js is installed with `pnpm env use --global 26.13.1`. That works only with the pnpm that `make setup` puts in `~/.local/share/pnpm`. A pnpm that was installed another way (with npm, or by your system) stops with `ERR_PNPM_CANNOT_MANAGE_NODE`. So when `make doctor` or `make setup` finds an old or missing Node.js and a pnpm that was not installed by `make setup`, it does not give that command. It says: Install Node.js 26 yourself (https://nodejs.org/en/download), then run `make doctor` again. (22.22.2 or later in 22 and 24.15 or later in 24 are accepted too; see "Which Node.js".) `make setup` does not try, and lists Node.js in what is left for you. The check looks at where the `pnpm` program is; it does not run it. Not verified on macOS.

`./bootstrap.sh`, `make setup` and `make doctor` still work as before. The installer calls the same code.

## The options

| Option | What it does |
|---|---|
| `--setup <key>` | One of `claude-code`, `qwen-code`, `opencode`, `claude-code-local`, `codex-local`, `codex`, `opencode-frontier`. See `choosing-a-setup.md`. Another word: every key is printed |
| `--no-sudo` | Never asks for `sudo` and never uses it. Prints the commands and stops. As root the installer needs no `sudo`: it still installs the browser's system packages, and prints the command first |
| `--yes` | Answers yes to the yes/no questions of the installer. For scripts. It never answers the questions about a model server |
| `--smoke-test` | After everything else, runs `make compat TOOL=<key>` once. It starts the AI tool for real, and a paid model spends tokens. `not complete` means the model did not try every action: run it again |
| `--check` | Also runs `make check`, the whole gate, at the end. CI uses it on the empty machine |
| `--no-check` | The default by its old name: ends with `make doctor` only. Not with `--check` |
| `--uninstall` | See "Undo" below |

Without `--setup`, the installer takes the setup you chose last time. The first time, that is `claude-code`.

Run `./install.sh --setup <other key>` to add a second setup. The first one stays.

## Where system commands run

Only on Linux with `apt-get`. On macOS, and on a Linux without `apt-get`, the installer prints what is missing and stops. You install it and run `./install.sh` again.

**On macOS** (an Apple chip, with [Homebrew](https://brew.sh)): `brew install git gh` gives the two tools the installer does not install there; `make`, `bash` and `curl` are part of macOS or of Apple's command line tools (`xcode-select --install`). The browser needs no system packages on macOS. Tried on one Mac (macOS 27, Apple M1 Pro) that had every tool already: `./install.sh` installed nothing and ended well, `make doctor` passed, also with a pnpm and a Node.js from Homebrew, and the whole gate (`make check`, with the browser test) passed. Not tried: the installer on a Mac with no tools yet, and a Mac with an Intel chip (the downloaded tools, gitleaks and osv-scanner, are the Apple-chip programs).

When you are already the administrator (root), the commands run without `sudo`. The command for the browser's system packages is not asked about as root: it is printed, then it runs.

`gh` on Linux comes from the package source of the `gh` project. The `gh` package of Ubuntu 24.04 is older than this project needs. On macOS, `brew install gh`.

## A local setup: the questions

When `.factory/local.env` is there, it is used as it is and nothing is asked. When it is missing, the installer asks and writes the file:

| Setup | Asked |
|---|---|
| `qwen-code`, `opencode` | The address of your model server, for the coding model. The name of the coding model. The name of the fast model. The address of the fast model (Enter: the same address) |
| `claude-code-local` | The same four, and the full path of your own Claude Code settings file for the gateway |
| `codex-local` | The same four, and the name of your profile in your Codex config |
| `codex` | Nothing. It is not a local setup: it installs Codex for the second review. Sign in yourself: `codex login` |
| `opencode-frontier` | Nothing. It is not a local setup: it installs OpenCode. Set `OPENCODE_MODEL=<provider>/<model>` in `.factory/config.env`, keep the provider's key in your shell, then run `make ai-tools-local` |

- **The factory uses two models**: one that writes code, and a fast one for short jobs. One model can do both: give its name twice. On some servers each model has its own address: then give the fast model's address at the fourth question.
- **A key is never asked and never written.** If your server wants a key, set it in the shell: `export LOCAL_API_KEY=...`. The installer says so before the questions and again in the last lines.
- An address starts with `http://` or `https://`. An address with a user or a password in it is refused and asked again.
- After writing, the installer asks each address for its list of models. No answer, or a model that is not in the list, is a **warning**. The setup goes on, and the warning is repeated in the last lines. A server that is down for a minute does not stop a setup.
- The installer does not start the gateway. Start it with `make gateway` (see `local-models.md`); it prints the path of the Claude Code settings file to give here. Your own gateway and settings file work too. The installer never opens your settings file: it checks only that the file is there.
- When the file is there but a value the setup needs is empty, the installer asks for that value only and adds it. Your other lines stay as you wrote them.

## Run it again

A second run installs nothing, asks nothing and rewrites no file, as long as every tool is at its wanted version. It runs `make doctor` again, and `make check` with `--check`.

After a step that failed (for example a wrong password for `sudo`), run `./install.sh` again. It starts from the top and passes over what is done.

## Without a terminal, and in CI

With no terminal, the installer asks nothing: every answer is no. A step that needs an answer stops and says what to do. `--yes` is the way to run without a terminal.

In CI no AI tool is installed, and steps 3 to 5 are skipped. The system tools of step 1 are not installed in CI either, also with `--yes`: the installer lists the ones that are missing and stops. Add them to the job. One system command does run in CI, when the job runs as root: the one for the browser's system packages. It is printed first.

## What it writes down

The installer keeps a record in `.factory/machine.json`. Git ignores it. It holds:

- the setups you chose,
- every program the installer itself installed, with the command it used,
- every project file it wrote,
- the value the git hooks setting had before.

A program that was already on your machine is not in the record. Python and the Python packages of the factory are not in it either: `uv` brings them before the installer starts. The record never holds an address, a model name or a key.

`make doctor` reads the record: it asks for the AI tool of the setups you chose, and the other AI tools are optional. With no record, `make doctor` asks for Claude Code, as before.

## Undo

    ./install.sh --uninstall

It shows what it will remove, asks once, then removes **only what the record lists in this folder**: `.factory/local.env` when the installer made it, the generated files of the local tools (`.qwen/`, `.opencode/`, `.codex/hooks.json`, `opencode.json`), and the git hooks setting, which goes back to its earlier value.

- `.env` is removed only when the installer made it and it is still as the installer made it from `.env.example`. Otherwise it is kept and named.
- A file that git tracks is never removed. `.claude/` is committed and is not touched. After an uninstall, `git status` is clean.
- No program is removed.

To remove the programs too:

    ./install.sh --uninstall --tools

Each program in the record is removed with the `uninstall` command of the tool list (Claude Code: the way it is installed now). A program with no such command is named with a link, not removed. The PATH line the installer added (step 6) is taken out of each start file the record names: only that marked line; every other byte of the file stays, line endings too. A start file that is a link stays a link, and a read-only one is left with a FAILED line that gives the line to take out. A start file the installer made is deleted when nothing else is in it and it is still a plain file with one name; when it has become a link (a dotfiles folder) or has a second name, it is emptied instead, so nothing outside the home folder goes. One thing stays: when the file did not end with a new line, the installer added one before its line, and that new line stays. Without `--tools` the line stays and is named, as the programs it is for are. The uninstall asks `Remove these? [y/n, Enter = n]`.

**Never removed, only named:** system packages installed with `sudo`; sign-ins; your own settings of any tool in your home folder; the lines that the installers of `uv` and pnpm added to your shell's start file; `uv`, Python and the Python packages of the factory, because the uninstall runs on them.

After `--uninstall --tools`:

- **The record goes**, although `uv` stays. To remove `uv` yourself: `rm ~/.local/bin/uv ~/.local/bin/uvx`. Do it last: `make` and the installer run on it.
- Node goes with pnpm's folder. The uninstall says so.
- When the installer replaced an old `gh`, the package source of `gh` stays: `/etc/apt/sources.list.d/github-cli.list` and `/etc/apt/keyrings/githubcli-archive-keyring.gpg`. You saw the commands that wrote them before you said yes. Remove the two files with `sudo rm` if you want to.

With no record, the uninstall says so and removes nothing.

## After the install

The installer does not set up the project board. To see your tasks as cards, follow "Set up the board" in `issues-and-board.md`.

## How it ends

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 1 | Something is left for you to do. The last lines say what |
| 2 | Wrong arguments, or a broken tool list |
| 130 | You stopped it with Ctrl-C |

## Not verified

- On macOS: the installer on a Mac with no tools yet, and a Mac with an Intel chip. What was tried there is in "Where system commands run".
- A Linux without `apt-get`.
- The uninstall command of pnpm on a machine where other programs use the same folder.
