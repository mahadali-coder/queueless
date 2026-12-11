# Installing the factory into another repository

`factory/install` places the factory layer into a git repository that was not made from this starter: the gate, the checkers, the git hooks, the CI job and the AI tool settings. It sets up a **repository**. To set up a **machine**, see `installing.md`.

    factory/install --tool <tools> --repo <path> [--owner @<handle>] [--dry-run]

Run it from a copy of this starter. It reads the starter's own files (only those git tracks) and writes into the repository named by `--repo`. **It never commits.** It prints one line per file, and you review and commit the changes yourself.

**Start from a clean tree on a new branch.** Git is the undo: to take an install back, you revert its commit. That only works when the install's changes are not mixed with your own. So the installer refuses (exit 2) a target with uncommitted changes, new files included, and says how many and the first one. `--allow-dirty` runs anyway; `--dry-run` never needs it. The starter must be clean too, in the files the installer copies or generates from: the record names the starter's commit, and uncommitted changes are not in it (`--allow-dirty-starter` runs anyway).

**`factory/` is reserved** for the factory layer. If the project already tracks files of its own in `factory/`, a first install refuses (exit 2) and names one of them: move them first. A `factory/` that already holds the factory layer (it has `factory/scripts/check.sh`) is not refused for this.

## The options

| Option | What it does |
|---|---|
| `--tool` | The AI tools: `claude-code`, `codex`, `opencode`, alone or separated by commas (`claude-code,codex`). `copilot` and `cursor` are on the roadmap: the command stops and says "Roadmap: not built yet". Any other name stops with the list of known names. On a second run the tools of the record are kept, and `--tool` can add one. |
| `--repo` | The top folder of the target repository. A folder inside a repository, a folder that is not git, or this starter itself is refused. A path with a space works. |
| `--owner` | `@<handle>`: the person who approves changes to the control files. Without it, no `CODEOWNERS` block is written, and the last lines say so. The handle is kept in the record. |
| `--dry-run` | Shows the lines with `would ` in front and writes nothing. |
| `--allow-dirty` | Runs although the target has uncommitted changes. Not needed with `--dry-run`. |
| `--allow-dirty-starter` | Runs although the starter's factory files have uncommitted changes. The record then names a commit that does not hold them. |
| `--allow-older` | Goes back to an older starter on purpose (see `upgrade.md`, "Which starter may run"). |

Exit codes: **0** done, no conflict. **1** done, with conflicts or hidden files listed (everything else was written). **2** refused, nothing written; or stopped while writing (a disk error), which it says: run it again once the cause is fixed, and the second run finishes the work.

## What is placed, and why

**Copied as they are:** `factory/scripts/`, `factory/validators/`, `factory/VERSION`, `factory/CHANGELOG.md`, `factory/factory.mk` and `.githooks/`. Also what the scripts need in order to run: `factory/pyproject.toml`, `factory/uv.lock`, `factory/.python-version`, `factory/tools.yaml`, `factory/gitleaks.toml`, `factory/osv-scanner.toml`, `factory/routing.yaml`, `factory/ai-tools/setups.yaml`, `factory/ai-tools/prices.yaml`, and each chosen tool's folder `factory/ai-tools/<tool>/`. Never copied: the starter's tests and evals, the gateway, the product skeleton (`backend/`, `frontend/`, `examples/`), `docs/`, `install.sh`, `bootstrap.sh` and the starter's other workflows.

**Generated:** the CI job `.github/workflows/factory-check.yml`. It is the starter's gate job without the browser step: for a pull request the gate comes from the default branch, so a change cannot weaken its own check. Also `.github/workflows/factory-nightly.yml`, the nightly run of the complete stage (see "Large repositories"). Also `.github/workflows/spec-review.yml` and `.github/workflows/spec-drift.yml`, the spec review and the weekly drift check, both off until you turn them on (see `checkers.md`, "The spec review in CI"). They see only the starter's product paths (`backend/src/`, `frontend/`, `deploy/`): in a repository with another layout the review reads only the spec and docs files, and a change to no such file passes with "nothing to review: no product file changed". For Claude Code it also generates `.claude/settings.json` (the hooks), the five checker agents, the `/validate` skill and `factory/ai-tools/claude-code.json`.

**A marked block in a file you share with the factory.** The installer writes only between its two marker lines, and text outside them is never changed. Do not edit inside the block.

| File | The block holds |
|---|---|
| `AGENTS.md` | The factory's rules: test first, `make check`, the checkers, `Step:` lines where `STEP_RECORD=on`, the control files, the never rules |
| `Makefile` | `include factory/factory.mk`: the targets `setup`, `doctor`, `check`, `readiness`, `progress-check`, `ai-tools-local` |
| `.gitignore` | The factory's working files, and each tool's machine files |
| `CODEOWNERS` | With `--owner`, in the file GitHub reads: `.github/CODEOWNERS` if it exists, else `CODEOWNERS`, else `docs/CODEOWNERS` if that exists (a new one is `CODEOWNERS`). If you add `.github/CODEOWNERS` later, the next run writes the block there and removes the old block from the file GitHub no longer reads (an edited one is kept and named): `/factory/`, `/.github/`, `/.githooks/`, `/.factory/config.env`, `/.factory/installed.json`, `/.factory/gitleaks.toml`, `/.factory/gitleaks-baseline.json`, `/AGENTS.md`, `/Makefile`, `/CODEOWNERS`, and `/.claude/` (plus `/CLAUDE.md` for Claude Code) |
| `CLAUDE.md` | Claude Code only: `@AGENTS.md`. Codex and OpenCode read `AGENTS.md` themselves |

**Written once (seed files):** `.factory/config.env`, `.factory/gitleaks.toml` (the project's own secret-scan allowlist; a repository that already holds test keys adds to it and takes a baseline, see "The project's own allowlist and baseline" in `the-gate.md`), a `README.md` in each of `changelog.d/` and `progress/steps/` (one file per change and per step, so parallel pull requests never conflict; the installer no longer writes the shared list `progress/step-index.txt`, and one that exists is still read, see `recording-progress.md`), and in a large repository the map and the folder files (see "Large repositories"). They are written only when they are missing, and never changed afterwards. If you delete one, it is not written again. `config.env` holds every setting, with the five step commands empty. Above each one the installer writes what it guessed from the files at the top of the repository, as a comment:

    # guess (package.json has a lint script): LINT_CMD=npm run lint
    LINT_CMD=

A guess is never a setting. `make check` fails ("LINT_CMD is empty") until you write each command yourself.

**Files your ignore rules hide.** If the project's `.gitignore` (or your global ignore file) hides a file the installer writes, for example `*.env` hides `.factory/config.env`, git would not commit it and CI would miss it. The installer prints `hidden <path>` for each one, then the lines to add to `.gitignore` outside the factory block, and ends with exit 1. It says so on every run until the file is no longer hidden.

- A rule that names the file itself, such as `*.env`: add `!/<path>`, for example `!/.factory/config.env`.
- A rule that ignores a whole folder above the file, such as `.claude/`: `!/.claude/settings.json` alone does nothing, because git cannot take back a file inside an ignored folder. The installer names the rule (its file and line) and prints lines that take the folder back, ignore everything in it, then take back the factory's entries:

  ```gitignore
  !/.claude/
  /.claude/*
  !/.claude/agents/
  !/.claude/settings.json
  !/.claude/skills/
  ```

  Put them below the rule. When the rule is in the project's own `.gitignore`, you may instead put `/.claude/*` in place of `.claude/` and keep the `!` lines. When it is in your global ignore file or `.git/info/exclude`, leave that file alone: the lines in `.gitignore` win over it.

**The record:** `.factory/installed.json` lists every file the installer wrote (and the map and folder files it found, see "Large repositories") (each path in one plain spelling, with no part named `.git` (any case), at any depth; a record that breaks this is refused), with its hash, the version, the tools and the owner. It has no time stamp, so a run that changes nothing leaves it unchanged. The record also names the starter commit the files came from (`starter_commit`). The record decides which files the installer may replace, so it is a control file and is in the `CODEOWNERS` block. A hand-edited hash in it can make the installer replace a file.

## What each tool gets

| Tool | Gets | Does not get yet |
|---|---|---|
| `claude-code` | Its hooks (`.claude/settings.json`), the five checker agents, the `/validate` skill, `CLAUDE.md` | — |
| `codex` | Its adapter folder, the `/validate` skill (in `.agents/skills/validate/`, the same text as Claude Code's), `.codex/config.toml` (sandbox writes only in the project, no network, data sharing off); its hook file is made per machine by `make ai-tools-local`. On the first start, trust the folder and its hook in the Codex TUI: Codex reads `.codex/config.toml` only in a trusted folder | **No checkers inside the session**: they run in your own shell, outside Codex, with `validate.sh ask <checker>`. By default a new read-only Codex session answers. Optional and stronger: a reviewer of another family with `--setup claude-code`; then install the factory with that tool too (`--tool codex,claude-code`: the reviewer of `claude-code` is in its adapter folder), and install and sign in to it on each machine (`./install.sh --setup claude-code`) |
| `opencode` | Its adapter folder, the `/validate` skill (in `.claude/skills/validate/`, which OpenCode reads), `.factory/local.env.example`; its settings, plugin and five read-only checker agents (`.opencode/agents/`) are made per machine by `make ai-tools-local` | — |

So an install with only `codex` has the skill, but its checkers run outside the session, by another setup, whose adapter folder it does not have: `validate.sh ask` then stops with "the reviewer driver of `claude-code` is not in this copy of the factory". For Codex, install with `--tool codex,claude-code`. That also gives `make cross-check` a second reviewer of another model family. An install with only `opencode` has the skill, and its checker agents are made on each machine. The installer's last lines say so too.

**OpenCode runs on a frontier model or on your local models.** For a frontier model (the setup `opencode-frontier`), set `OPENCODE_MODEL` in `.factory/config.env` to `<provider>/<model>`, as OpenCode names it, and keep the provider's key in your shell. For local models (the setup `opencode`), leave `OPENCODE_MODEL` empty, copy `.factory/local.env.example` to `.factory/local.env` and fill it in. Then run `make ai-tools-local`. With neither, it stops with one line that says so. `.factory/local.env`, `opencode.json` and `.opencode/` (with its agents) are ignored by git and never committed.

## After the install

1. Read the changes: `git status`.
2. Fill in each command in `.factory/config.env`. Take a step out of `REQUIRED_STEPS` only when the project cannot have it, for example `dep_audit` with no lock file.
3. In a new repository, push the default branch to the remote first (`git push -u origin main`). The pre-push hook runs the checks, which compare with `origin/main`, so the first push fails if that branch is not on the remote yet. Then `git config core.hooksPath .githooks`.
4. `make setup`, then `make doctor`.
5. For Codex or OpenCode: `make ai-tools-local` (OpenCode after step 2 of its paragraph above).
6. `make check`, then commit the changes yourself, and open the first pull request (below).

If the installer created your `Makefile`, its default goal is `setup`, because `factory.mk` comes first. `PROGRESS_RANGE` and `BASE_REF` assume a default branch named `main`. Set `BASE_REF` in `config.env` if yours has another name.
The workflow `.github/workflows/factory-check.yml` also runs on `main` and takes the gate from it; with another name, CI is not verified.

**The first pull request.** For a pull request the CI job takes the gate from the default branch, so a change cannot weaken its own check. On the first pull request, the one that installs the factory, the default branch has no gate yet. Then, and only then, the job checks the change with the change's own gate and shows a warning that says so. There is nothing on the default branch a change could weaken. The job runs on `pull_request`, never `pull_request_target`: it has no secrets, its token is read-only, and on a first install the one step that is handed the token (finding the issue) is skipped. That step is skipped by an output of an earlier step, which the change's code, run later, cannot change. Once this pull request is merged, every later one takes the gate from the default branch. Make the check required (branch protection or a ruleset) after that merge.

`make setup` and `make doctor` skip the starter's product tools (the backend's and the frontend's packages and the browser) while `PRODUCT_PARTS` is empty: they say `not needed: PRODUCT_PARTS names no backend`.

## What the gate does here

The gate is the same `make check` as in the starter, with your commands. Some of its parts assume the starter's own layout, so in an installed project:

| Part | Here |
|---|---|
| Product parts (`PRODUCT_PARTS`) | Empty. Your own commands check your code |
| The file-length rule and the changelog rule | **Not run.** They run inside the starter's product check, which your commands do not call. The gate does not list them |
| Gate files (`GATE_FILES`) | Empty: nothing is brought from the default branch |
| `routing` | Printed as `not run` while there is no model scorecard, never as a pass |
| `issue_link` | `ISSUE_LINK` is empty, so the step is shown as `skipped`. Set it to `required` when you use issues |

## Running it again

A second run with nothing changed prints `nothing to change`, and every file stays the same, with the same times. A file of yours that is equal to the factory's copy is taken into the record. A run without `--upgrade` runs only from the starter commit in the record (see `upgrade.md`), so it removes only what the project itself made unneeded, such as the old `CODEOWNERS` block after you add `.github/CODEOWNERS`.

`make doctor` names every `.new` file the installer left that is still there, and fails until each one is merged or deleted.

## When a file was edited

The installer never overwrites an edit. When it would, it writes the new version **beside** the file as `<name>.new`, prints a `conflict` line, writes everything else, and ends with exit 1.

| What it finds | What it does |
|---|---|
| A file it wrote, unchanged since | Writes the new version (`update`), or nothing |
| A file it wrote that you edited, or deleted | `conflict <path>: edited since the last install` (or `deleted since …`). The new version is in `<path>.new`. Your edit stays. A deleted file is not put back |
| A file of yours at a path it wants | `conflict <path>: a file of the project is in the way`. Your file stays, and the new version is in `<path>.new` |
| Its block, edited by hand | `conflict <file>: the block of the factory layer was edited`. `<file>.new` holds the whole file with the new block. Text outside the block is never changed |
| Its block, removed by you (or the whole file, such as `CLAUDE.md`, deleted) | `conflict <file>: the block of the factory layer was removed` (or `deleted since the last install`). It is not put back: `<file>.new` holds the file with the block. Delete the `.new` to keep it out; the line is listed on every run |
| Broken markers (a begin with no end, two begins, an end first) | Refuses the whole run: exit 2, the file and line named, nothing written |
| A `Makefile` with its own `check`, `doctor`, `setup`, `readiness`, `progress-check` or `ai-tools-local` (anywhere on a rule line) | No `include` line. `conflict Makefile: it already has a target '<name>'`. Rename yours, or include `factory/factory.mk` yourself |
| A `GNUmakefile` or `makefile` (GNU make reads them before `Makefile`) | No `include` line. `conflict Makefile: make reads <name> before Makefile`. Add `include factory/factory.mk` to that file yourself |
| A `Makefile` that is a link | No `include` line, see below |

**To settle a conflict:** merge by hand. Then either make the file equal to its `.new` (the next run takes the file into the record and names the old `.new` once, so you can delete it), or keep your own version. A kept edit is listed on every run. **Merge or delete every `.new` before you commit:** git does not ignore them. Never edit inside a block: put your own text outside it.

**A `.new` that is not the installer's.** The installer writes `<path>.new` only when that name is free, already holds the same text, or holds a `.new` it wrote itself (the record keeps its hash). A `.new` of your own at that name, or one you half merged, is never overwritten: the line says `<path>.new exists and is not ours; move it away`. Move it, then run again.

**Links and other things in the way.** Before anything is compared, every path the installer would write is checked: the path, each folder above it, and `<path>.new`. If any of them is a link, the line is `conflict <path>: a link; the installer does not write through links`, and nothing is written there. The same holds for a folder or a special file (such as a FIFO) where a file is wanted (`not a regular file`), and for a file where a folder is wanted (`<name> is a file, not a folder`): a conflict, never replaced. A link at `.factory/installed.json` refuses the whole run. The installer writes each file through a temporary file in the same folder, created fresh, then renamed. The record is written last, so a run that is cut off is finished by the next one.

**A `Makefile` that is a link.** Some projects keep their real makefile elsewhere, with a link at the top (Kubernetes: `Makefile -> build/root/Makefile`). The installer does not write through the link, so it adds no `include` line, and the project has no `make check` until a person adds one:

- The link leads to a file inside the repository: the line is `conflict Makefile: a link to <file>; ... Add the line 'include factory/factory.mk' to <file> yourself`, and "Next, as a person" says the same. Add that line to `<file>` (at the end is fine; the path is from the top folder, where you run `make`). The next run finds it there and has nothing left to do for `Makefile`. Write the line exactly as shown: a form such as `include $(CURDIR)/factory/factory.mk` works for make, but the installer does not recognise it and keeps the conflict. This one read of the linked file is on purpose and only for a file inside the repository; nothing is ever written through the link.
- The link leads outside the repository, or to nothing: the line is `conflict Makefile: a link that does not lead to a file inside the repository`. Add the `include` line to the file that make reads, or replace the link with a file. The line is listed on every run, because the installer never reads outside the repository.

Until then, run the gate without make: `factory/scripts/check.sh --full`, which is what `make check` runs.

## Upgrades

To move to a newer version of the factory layer: `factory/install --upgrade --repo <path>`. See `upgrade.md`.

## Large repositories

**The map and the folder files.** The installer adds two kinds of text that help an AI tool find its way in a large repository. A person fills them in.

- **The map:** a block in `AGENTS.md` with one row per top folder: what the folder really is, and where its name misleads. It is added only when `AGENTS.md` has no map yet (no map markers and no `## Map` heading). It goes after the first line of the file, or after the factory block when the file starts with it. The installer writes it in the same write as its own block, and records it as `AGENTS.md#map`.
- **The folder files:** a short `AGENTS.md` in each folder of a gate part (`GATE_PARTS`), or, with no parts, in each top folder with at least 10,000 lines of source code. Only where the folder has no `AGENTS.md` and no `CLAUDE.md`. Vendored folders (such as `vendor/`) are never touched.

Both are seeds: written once when missing, then never compared, changed or removed, also by an upgrade. If you delete the map or a folder file, it is not put back: the run prints `seed AGENTS.md#map: kept out (removed by a person)` (or the folder file's path). `make context-files` adds them later, for example after you add gate parts, and adds them to the record too. A map in its markers, or a folder `AGENTS.md` that git tracks in a chosen folder, that is already there when the installer runs (made by an earlier `make context-files`, or merged from a `.new`) is taken into the record as it is. A folder whose name holds `#` gets no folder file from the installer: the record would read the name as a block of a file.

**The new settings** in `.factory/config.env`:

| Setting | What it does |
|---|---|
| `GATE_PARTS=` | The names of the gate parts, each with `PART_<NAME>_PATHS` and its own commands. Empty: the gate runs every step on the whole tree, as in a small project |
| `GATE_ALL_PATHS=` | A change to one of these paths runs every part (for example `go.mod`) |
| `COMPLETE_STAGE=before-merge` | When CI runs the complete stage (every part): `before-merge`, after the changed stage on each pull request, or `nightly`, on the default branch each night |
| `GATE_PARTS_FROM_LINES=100000` | Lines of tracked source from which `make readiness` expects `GATE_PARTS`. Advice only |
| `GATE_LIMIT_MINUTES=` | Minutes the full gate may take, as the median of the last ten runs. `make readiness` compares; empty gives `unknown`. Advice only |

**The two workflows.** `factory-check.yml` runs the changed stage (only the parts a change touches), then the complete stage, under one gate run. With no `GATE_PARTS` the gate prints the complete stage as `not run` and checks what it checks today. When the gate on the default branch is older than the stages, it prints "the gate on main has no stages yet" and runs as before. Every install also gets `factory-nightly.yml`. In a project with no `GATE_PARTS`, or without `COMPLETE_STAGE=nightly`, it only prints "nightly complete stage: not set". A red nightly run blocks no merge, so watch the Actions tab.

**On a large repository:** the installer reads the starter's tracked files and, in the target, the paths it would write (it hashes those). The guess for `config.env` reads only the files at the top. To choose the folder files, it lists the files git tracks and counts the lines of the source files (a file over 2 MB is skipped), unless gate parts are set. On Kubernetes (3.9 million lines of Go) a dry run and a real run each took about 1.5 s, under shared load. A project whose `Makefile` is a link gets no make targets until you add the include line. The gate's own time is that of your commands. See `large-code-bases.md`.

## Tried on

An existing open-source JavaScript package (npm, no TypeScript, no Python, MIT, with `lint` and `test:node` scripts), at its newest tag, with all three tools. The person's steps: `LINT_CMD=npm run lint` (the guess); `TEST_CMD=npm run test:node` (not the guess: the package's `test` script also runs browser tests and the lint); `typecheck` and `dep_audit` taken out of `REQUIRED_STEPS` (no TypeScript, no lock file in the repository); `BASE_REF=origin/master`; one lint error of the package's own fixed first. Then `make setup`, `make doctor` and `make check` passed, and `make readiness` gave a score. A lint error planted in one file made `make check` and the commit hook fail. A second install left `git status` unchanged. The run found two things, both fixed: setup and doctor asked for the starter's product tools, and `make readiness` did not see JavaScript test files. The Go and Rust guesses are proven by unit tests only.

## Not verified

- macOS.
- A repository with git submodules.
- `factory.mk`'s `SHELL` and `PATH` lines in a project whose own `Makefile` sets them too.
- Codex's hook on a path with a space: `cx_generate.py` writes a hook command that works only when the path has no space.
- The CI job in a real installed repository on a code host, including the first pull request. The workflow's steps for it are tested as shell scripts only.
