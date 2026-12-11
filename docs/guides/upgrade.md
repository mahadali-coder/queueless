# Upgrading the factory layer

The factory layer has one version number, `factory/VERSION`, and its own changelog, `factory/CHANGELOG.md`, which lists what each version changed. How a project moves to a newer version depends on how it got the layer:

- it used the installer (`factory/install`, see `installing-into-a-repo.md`): the next section;
- it was made by `./factory-setup` with a fresh history (the default): it has the installer's record, so the next section holds; read "A project made with ./factory-setup" after it;
- it copied the whole starter, or was made by `./factory-setup --keep-history`: "A project that copied the whole starter".

## A project that used the installer

From a copy of the starter at the newer version, with its whole history (not a shallow clone), and from a clean tree on a new branch of the project:

    factory/install --upgrade --repo <path> [--tool <another tool>] [--dry-run]

As for an install, a project with uncommitted changes is refused unless you give `--allow-dirty`.

The project's `.factory/installed.json` says which version it has, which tools and which owner. `--upgrade` keeps them. `--tool` can add a tool, and `--owner` can set a new owner. `--dry-run` shows the lines and writes nothing. As with an install, **it never commits**: read the changes with `git status`, then commit them yourself.

What each printed line means:

| Line | Meaning |
|---|---|
| `update <path>` | The file was as the installer left it, and the new version is written |
| `create <path>` | A new file of the new version |
| `conflict <path>: edited since the last install; the new version is in <path>.new` | You changed the file. Your edit stays and the new version is beside it. Merge by hand, as in `installing-into-a-repo.md`, "When a file was edited" |
| `remove <path>` | The new version no longer has this file, and nobody edited it |
| `remove <file>: the block of the factory layer` | The new version no longer writes this block. The block and its markers go, and the rest of the file stays. A file that held only the block is removed |
| `keep <path>: no longer part of the factory; kept because it was edited` | The new version dropped it, but you changed it, so it is yours now. It leaves the record |
| `keep <path>: a link; the installer does not remove through links` | Nothing is removed through a link or under a linked folder |
| `seed <path>: kept out (removed by a person)` | A file written once (such as `progress/steps/README.md`) that you deleted. It is not written again |

Seed files keep their old wording after an upgrade, because a seed is never rewritten: `progress/step-index.txt` still says "One step ID per line ... `make progress-check` looks for that ID here", and `progress/steps/README.md` still says a step may be "a line in the progress file". The managed block in `AGENTS.md` is updated and wins: a step is its own file `progress/steps/<step ID>.md`, and nobody adds a line to the list. To remove the list, see "Move-over" in `recording-progress.md` (`git rm progress/step-index.txt`).

After the lines it prints the sections of `factory/CHANGELOG.md` between your version and the new one. Then, under **"New settings: add them to .factory/config.env yourself"**, it prints each setting the new version reads that your `config.env` lacks, with its comment. The installer never writes into `config.env` after the first install, so you add those lines yourself.

Exit codes are as for an install: 0 done, 1 done with conflicts, 2 refused with nothing written, or stopped while writing (a disk error), which it says: some files were written and the record was not, so run it again once the cause is fixed. It refuses (2):

- with no record: "not installed here; run without --upgrade";
- when the starter is older than the record, by version or by commit (below): the installer never goes back. **Git is the undo**: to go back, revert the commit of the upgrade;
- a plain run (without `--upgrade`) on an older install: "installed <old>, this starter is <new>: run with --upgrade", or the same for a newer commit at the same version.

**Which starter may run.** One version number names many contents until it is released, so the record also names the starter commit the files came from (`starter_commit` in `.factory/installed.json`). Each run compares it with the commit of the starter it runs from:

| The running starter's commit | A plain run | `--upgrade` |
|---|---|---|
| The same | Runs | Runs; `already at <version>` when there is nothing to write |
| Newer: the recorded commit is in its history | Refused: run with `--upgrade` | Runs, and also prints the changelog lines not released yet |
| Older: it is in the recorded commit's history | Refused | Refused |
| Unknown: it does not have the recorded commit (a shallow clone, another copy of the starter), or neither comes after the other | Refused | Refused |
| None: a record of an earlier installer | Refused: run with `--upgrade` once | Runs, and the record names the commit from then on |

`--allow-older` runs in the rows "Older" and "Unknown": use it only to go back on purpose. So a plain run never brings another starter's files, and never removes a file because another starter dropped it.

**For the people who change the starter.** A change to a file the installer copies or generates from adds a file `factory/changelog.d/<issue>-<short-name>.md` with one line that starts with `- ` (a line under `## Unreleased` in `factory/CHANGELOG.md` still counts). The gate checks this in the starter (`FACTORY_CHANGELOG_RULE=required`; an installed project leaves it empty). A person releases a version with `make release VERSION=<x.y.z> STEP=<step>`, which moves the lines and the entries of both changelogs under `## <x.y.z> - <date>` and writes the same number in `factory/VERSION` (see [releasing.md](releasing.md)). An upgrade also prints the entry files not released yet.

**From 0.2.0 or 0.3.0 to 0.4.0.** The upgrade adds the map in `AGENTS.md` and the folder `AGENTS.md` files only when they are missing (see `installing-into-a-repo.md`, "Large repositories"), and it never changes or removes them later. Proven on a 0.2.0 state built by hand in a test; a real run from the 0.2.0 code is not verified.

**Large repositories.** The upgrade reads the starter's tracked files and, in the project, the paths in the record and the paths it would write (it hashes those). To choose the folder files it also counts the lines of the tracked source files, unless gate parts are set, so on a very large project that count adds to its time. **Proven on a small repository only.** It was run for real from version 0.1.0 to 0.2.0 on a small sample project.

## A project made with ./factory-setup

`./factory-setup` starts a new project on a fresh history by default (`setup.md`, "Fresh or kept history"): `main` holds none of the starter's commits, so a `git merge` from the starter does not fit. Its first commit adds `.factory/installed.json` as the installer would write it after an install of the same starter, at the same commit, into that tree: every tool the starter has (`claude-code`, `codex`, `opencode`), no CODEOWNERS block (the project's `CODEOWNERS` is its own), and the starter commit the project came from. So the project upgrades with the installer, as in the section above:

    factory/install --upgrade --repo <path> --dry-run

run from a full clone of the newer starter (not a shallow one), on a new branch of the project. Take the latest release, as a new project does (see [setup.md](setup.md), "Start from the latest release"): `TAG=$(gh release view -R ElevexAISystems/factory-starter --json tagName -q .tagName)`, then `gh repo clone ElevexAISystems/factory-starter <folder> -- --branch "$TAG"`.

The factory layer's own files (`factory/scripts/`, `factory/validators/`, `.githooks/` and the rest the installer copies) are recorded as they are, so an upgrade updates each one nobody edited. A few files have the starter's own shape, not the installer's, and an upgrade never writes over them: each one gets `conflict <path>: ...; the new version is in <path>.new`, every time:

- the files the starter generates itself (`.claude/agents/`, `.claude/skills/`, `.agents/skills/`, `.codex/config.toml`, `factory/ai-tools/claude-code.json`: they say "Generated by `make ai-tools`"), and the two workflows `factory-check.yml` and `factory-nightly.yml` (the starter's also install the browser for the frontend tests);
- `AGENTS.md`, `Makefile` and `.gitignore`, which hold the starter's own text and no marked block, and `CLAUDE.md`, which the starter does not have.

Read each `.new`, take what you want into the file (for the generated files, `make ai-tools` writes them again from the new `factory/`), and delete the `.new` before you commit. The line `seed .factory/gitleaks.toml: kept out (removed by a person)` is expected too: the starter's own `factory/gitleaks.toml` is used. An upgrade from the same starter commit writes over no file of the project and removes none; it prints only the lines above and an update of the record (tested with `--dry-run`). The files outside the installer's layer (the other workflows, `docs/guides/`, the product skeleton) are not updated this way: take what you want from the newer starter by hand (`git show starter/main:<path>`). **Not verified:** an upgrade of such a project from a newer starter; only the same-starter case is tested.

## Node.js 26 (1.0.13)

From 1.0.13, `make setup` installs exactly Node.js 26.13.1 (CI too) and the frontend image is built on `node:26-slim` 26.13.1 (pinned by digest); the starter is tested on it. A project on Node.js 22 (22.22.2 or later) or 24 (24.15 or later) keeps working: `make doctor` and the gate accept the range `^22.22.2 || ^24.15.0 || ^26.0.0` (`factory/tools.yaml`, `engines.node` in `frontend/package.json`). To move a machine to 26: `pnpm env use --global 26` with the pnpm of `make setup` (for a Node.js from Homebrew, which has no `node@26`: `brew upgrade node`, then check that `node --version` shows v26; from nvm: `nvm install 26 && nvm alias default 26`), then `make doctor`. On Linux, Node.js 26 needs the system library `libatomic1`, and the factory now requires it whatever Node.js line you use: `./install.sh` installs it in its first step. A project installed with `factory/install`: the upgrade leaves `.github/workflows/factory-check.yml` and `factory-nightly.yml` as `.new` conflicts, and CI stops at `MISSING libatomic` until their first step installs it. Take `libatomic1` into that step's apt line from the `.new` files: `run: apt-get update && apt-get install -y --no-install-recommends git make curl ca-certificates libatomic1` in `factory-check.yml`, and the same with `python3 libatomic1` at the end in `factory-nightly.yml`. A project's own frontend image moves with the starter's `deploy/frontend.Dockerfile`: Node.js 25 and later ship no corepack, so it installs pnpm with `npm install --global pnpm@<the version of packageManager>` instead of `corepack enable`. Keep that version equal to `packageManager` in `frontend/package.json` (a deploy test checks it).

## A project that copied the whole starter

Merge the starter repository into the project. A project cloned from the starter shares its history, so a merge brings every change: the factory layer, its tests, the guides, the workflows, the `Makefile` and the product skeleton.

Merge the latest release, not the starter's `main`: `main` may hold work that is not released yet. A release is a tag `v<x.y.z>`, like `v1.0.6`; the latest release is the one new projects start from, `gh release view -R ElevexAISystems/factory-starter --json tagName -q .tagName`.

First check that the project shares that history:

    git remote add starter https://github.com/<owner>/factory-starter.git   # once
    git fetch --tags starter
    git merge-base HEAD v<x.y.z>

Skip the first line if `git remote` already lists `starter`: `./factory-setup --keep-history` and the steps of `make new-project` add it. Then `git remote add` fails with "remote starter already exists"; that is fine.

The last line must print a commit. If it prints nothing and the project has `.factory/installed.json`, it was made by `./factory-setup` with a fresh history: see the section above. If it prints nothing otherwise, the project was made from a downloaded archive, by copying files, or with a code host's "use this template" button, and `git merge` would stop with "refusing to merge unrelated histories". **That case is not supported yet.** Do not force the merge with `--allow-unrelated-histories`: every file both sides have would conflict, and that way was never tried. `factory/install --upgrade` does not fit either: the project has no `.factory/installed.json`, because the installer never wrote its files.

With a commit printed, merge on a branch of its own, made with `make start`, as for any other change:

    git merge v<x.y.z>

Then settle the conflicts (below), run the four checks (`make test-factory`, `make doctor`, `make check`, and the CI checks after the push), and open the pull request. Write in it the release you merged (`v<x.y.z>`, the same as `factory/VERSION`) and what you settled by hand.

The checks take longer on this branch. The merge changes control files (`factory/`, `.github/` and the rest), so `make check` runs the factory's own tests even with `FACTORY_TESTS=when-changed`: about 15 minutes, against about 2 for a product change. A line `note: the factory's tests run: the change brings the starter's factory ...` says why. The test step runs the factory's tests first (`TEST_CMD` joins them with `&&`), so when one of them fails, the product's tests do not run: fix the failure, then run `make check` again.

The starter's own commits bring their step IDs, and the merge brings the starter's own record: its step files (`progress/steps/P*.md`), its proof files (`progress/evidence/`) and a few tests of its own history. With `STEP_RECORD=off` nothing reads them. Keep them: they are the starter's, and a later merge then brings their changes with no conflict. Your own commits in the pull request (the settled files, any adapter) end with your step ID where `STEP_RECORD=on` in `.factory/config.env`. To back out at any point before the merge is committed: `git merge --abort`.

**How to settle a conflict.** One rule for every file:

- Files of the factory layer (`factory/`, `.github/workflows/`, `.githooks/`, `docs/guides/`): take the starter's side, then put back the project's own settings and additions.
- Product files (the project's own code, tests and docs): keep the project's side. When a starter change needs product code, add that code to the project (as in the `make user` case below).
- A whole file that `make new-project` deleted (a file of an example module) and the starter has since changed: `git status` shows it as "deleted by us" (`DU`). Keep it deleted: `git rm <path>`.
- Lines that `make new-project` removed from a shared file (registry lines, packages, settings) and the starter has since changed: an ordinary conflict in that file (`UU`). Keep your side's removal and settle the rest of the file. Never `git rm` such a file.
- A new example module that the starter added after `make new-project` arrives with no conflict. Delete it if you do not want it.
- `.factory/config.env`: take the starter's text and its new lines, then put back the project's own values (the owners, the board, `PRODUCT_PARTS`, its commands) and the three settings of 1.0.5 below (`STEP_RECORD=off`, `CHANGELOG_RECORD=off`, `FACTORY_TESTS=when-changed`). It conflicts in every project that setup filled in.
- A starter test that the project changed itself (for example to pass with its own values): take the starter's side. If the starter fixed the same thing, drop the project's change.
- `README.md` and `CHANGELOG.md`: keep the project's text. `progress/step-index.txt` (old projects only): keep both sides.

**What the trials met.** A merge will meet other files each time; the rule above still holds.

The latest trial moved a project made from 1.0.3 (with `--keep-history`) to 1.0.5 with `git merge v1.0.5`. The merge changed 198 files and had conflicts in four:

| File | Why | Settle it |
|---|---|---|
| `.factory/config.env` | The project had set `QUEUE_APPROVERS`; the starter changed the comment below it. | The starter's text, the project's value. Then set the three settings of 1.0.5 (below). |
| `README.md` | Both sides changed it. | Keep the project's text: `git checkout --ours README.md`. |
| The README of the example module (`examples/<name>/README.md`) | `make new-project` had deleted it; the starter changed it (`DU`). | Keep it deleted: `git rm examples/<name>/README.md`. |
| `factory/tests/test_labels.py` | The project had patched this starter test to pass with its own `QUEUE_APPROVERS`; 1.0.5 fixed the same test another way. | Take the starter's side: `git checkout --theirs factory/tests/test_labels.py`. |

The first trial moved a project from an early version to 0.2.0 (124 changed paths), with conflicts in three files:

| File | Why | Settle it |
|---|---|---|
| `Makefile` | The starter moved its targets into `factory/factory.mk` and changed the `.PHONY` line; the project had added targets of its own. | Take the starter's lines, then put the project's own targets back. If the project had its own target with a name the starter now has (for example `user`), the starter's wins: its tests check that target. Move what the project's target did into the product side (see the next point). |
| `factory/tools.yaml` | Both sides changed a comment. | Take the starter's text, then put back any setting the project changed. |
| `progress/step-index.txt` | Both sides added step IDs. | Keep both. |

**A target the starter now owns.** The starter's `make user` runs `python -m app.user` with `NEW_USER_EMAIL`, `NEW_USER_ROLE` and `NEW_USER_PARENT`. A project that made its own account command adds a small `backend/src/app/user.py` that runs that command, and reads the `NEW_USER_*` values where it reads its other settings. Keep to the project's own rules (for example, a boundary test that forbids imports across modules), and add a test. Until the starter's `make user` puts the backend on the path itself, it cannot import `app` from the top folder in such a project; one line in the project's `Makefile` fixes it:

    user: export PYTHONPATH := $(CURDIR)/backend/src

Remove that line once the starter's own recipe sets the path. A later merge may show it as a conflict in the `Makefile`.

**A setting that arrives with the merge.** The merge brings `FACTORY_CHANGELOG_RULE=required` in `.factory/config.env`. In the project it asks for a line in `factory/CHANGELOG.md` whenever the project changes a factory file that the installer copies or generates from. A project that never changes those files is not hurt by it. A project that does may set the value empty.

From 1.0.5 the merge also brings the starter's own record and test settings: `STEP_RECORD=on`, `CHANGELOG_RECORD=on` and `FACTORY_TESTS=always`. A project made before 1.0.5 has none of these lines, so they arrive with no conflict, and the project would then need a step file and a `Step:` line on each commit, a `changelog.d/` file for each product change, and the factory's own tests in every full check. Unless the project wants the starter's journal, set them to `STEP_RECORD=off`, `CHANGELOG_RECORD=off` and `FACTORY_TESTS=when-changed` in `.factory/config.env`, in the same merge commit. A team that ships versions to its customers may keep `CHANGELOG_RECORD=on`.

**Why not the installer.** `factory/install --upgrade` carries the factory layer only: the scripts, the generated files and the marked blocks. That is its design, for a project that did not copy the starter. In a project that copied the whole starter, it leaves the factory's own tests, the guides, the workflows and the `Makefile` at the old version. In the same trial it brought 14 of the 124 changed paths, 15 factory tests then failed, and the person needed 17 hand steps against 7 for the merge.
