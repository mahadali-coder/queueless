# Releasing: the release check

Before a commit is shared with anyone new, `make release-check` checks that one exact commit. It makes a fresh clone with full history in a new temporary folder, checks out the commit, and runs every step on it. It works for the starter and for any other repository.

```
make release-check DENYLIST=<path> [SOURCE=<git url or folder>] [REF=<tag or commit>] [LOG=<path>] [TEST="<command>"]
```

- `DENYLIST` is required: a file with one word per line that must never be shared (names, host names, customer names). Without it the command stops before it clones anything. The list is never copied, printed or logged; only the lines that match are printed. Keep the list out of git.
- `SOURCE` is a git URL or a folder. The default is this repository's `origin`. A folder is cloned with `--no-hardlinks`, so the check is still a fresh clone and never changes the folder. A folder holds only the commits and tags already fetched into it: run `git -C <folder> fetch origin --tags` first.
- `REF` is a tag, a branch of the source, or a commit ID. The default is `main`. A commit that only a remote-tracking branch of the folder reaches can be given by its full ID.
- `LOG` is where the log goes. The default is a file in the temporary folder, outside the clone. The last printed line says where it is.
- `TEST` is the test command of a repository that is not a starter, run with `sh -c` in the clone.

The values count only from the command line. No option skips a step. Every step prints `pass`, `fail`, `not run` or `not applicable`, with its time. Any `fail` or `not run` fails the command (exit 1).

## The log

```
commit <full commit ID>
tag: <name> | none | ambiguous
date: <YYYY-MM-DD, UTC>
step <n> <name>: <state> (<seconds> s)
  <the step's lines>
...
result: pass | fail
```

The tag line names the one tag of the form `v*` that points at the commit; two or more is `ambiguous`.

## The steps

They run in the order 1, 3, 4, 5, 6, 2, 7: step 2 reads the packages that step 6 installed.

| # | Step | Fails when |
|---|---|---|
| 1 | Tracked files | an ignored file was forced in (`git ls-files -ci --exclude-standard`); a link points outside the repository; a database file (`*.db`, `*.sqlite*`); a `.env` or `.env.*` file other than `*.example`; no `LICENSE` at the top, or an empty one; a `factory/tools.yaml` that is not a list; a `factory/tools.yaml` entry with no `licence` |
| 2 | Licences | Prints name, version and licence of every package in every `uv.lock` (read from the installed package's metadata), of the frontend lock file (`pnpm licenses list --json`) and of every `factory/tools.yaml` entry. Fails when a licence is unknown. A folder with a lock file and nothing installed is installed first (`uv sync --frozen`, `pnpm install --frozen-lockfile --ignore-scripts`). `not run` when step 6 did not pass |
| 3 | Secrets | the secret scanner (`gitleaks git`) finds a secret in any commit of the history, with this factory's `factory/gitleaks.toml`, never the clone's |
| 4 | Leaks | a word of the list (whole word, any case) or a private address (`10.x`, `192.168.x`, `172.16-31.x`; `uv.lock` skipped) is in a tracked file or its name, in a path or a line any commit added (renamed and deleted paths too), in a commit message, in an author, committer or tagger name or email, in a tag name or in a tag message. Prints `file <path>:<line>`, `file <path>: name`, `commit <id> <path>`, `commit <id> path`, `commit <id> message`, `person` or `tag <name>`, with the line |
| 5 | People and links | Print only, for a person to approve: every author, committer and tagger name and email; every trailer and other `Key: value` line of the commit messages (`Co-Authored-By`, `Signed-off-by`, session links); the hosts of the links in commit and tag messages |
| 6 | Build | A starter (it has `factory/factory.mk` and `bootstrap.sh`): `./bootstrap.sh`, `make setup`, `make doctor`, `make check` in the clone. Another repository: `not applicable`, and a line `step 6 test` runs `TEST` instead; with no `TEST` it is `not run` |
| 7 | New project | A starter: a second copy, `make setup`, `make new-project NAME=trial`, `make check` there. Another repository: `not applicable` |

A match in the history fails step 3 or 4 even when a later commit removed it, because the history is shared too. The fix is to rewrite the history, then run the check again.

A package whose metadata names no licence can be named by hand in `factory/licence-notes.yaml` (`package`, exact `version`, `licence`, `source`: the URL of the licence text). Step 2 then prints `(from notes)`. A note for another version does not apply.

Steps 3 and 4 run git with no user or system git config (`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`), with `--root` and no textconv, so a setting such as `log.showRoot = false` cannot hide part of the history. Only the clone itself uses your config, for the credentials of a git URL.

## Sharing a release

There is no mirror. The repository itself is shared: the people who need it are invited to it on GitHub, and they see its full history. So check that history with `make release-check` before you invite anyone new.

New projects start from the latest release: the README's "Start here" finds it with `gh release view` (the newest GitHub release, not the newest tag) and clones that tag, and `./factory-setup --new` says which release it started from (see [setup.md](setup.md), "Start from the latest release"). So a release becomes the starting point of every new project once its GitHub release is made; a tag alone is not enough.

A release of the starter takes three steps: one command, the release pull request, and the release job after the merge. The target, from `make release` to the published release, is about 15 to 20 minutes, most of it the full check of the pull request (with the faster pre-push check and CI of #388, #399 and #400).

### 1. `make release`

```
make release VERSION=x.y.z [STEP=<step>, only where STEP_RECORD=on] [ISSUE=<n>] [CO_AUTHOR="Name <address>"]
```

Run it on the release branch (for example `release-x.y.z`) with every change committed. It does every preparation step, in this order:

1. `make changelog-release VERSION=x.y.z` for the product (`changelog.d/` into `CHANGELOG.md`) and `WHICH=factory` for the factory layer (`factory/changelog.d/` into `factory/CHANGELOG.md`). Either may hold the release's entries; one with none changes nothing.
2. `factory/VERSION` says `x.y.z`.
3. The line that starts `Version x.y.z.` in `README.md` and in `docs/STATUS.md`.
4. The version in the install goldens (`factory/tests/golden/install/*/installed.json.golden`).
5. The step file `progress/steps/<STEP>.md`, where `STEP_RECORD=on`, with what the command knows (the issues of the entry files, what it did); add the rest. A step file already there is kept.
6. One commit `Release x.y.z` (with `Refs #<ISSUE>` when given, `Step: <STEP>`, and the `Co-Authored-By` trailer when `CO_AUTHOR` is given).
7. Last, the record of the control files, `factory/RELEASE_TREE` (`python3 factory/scripts/release_tree.py --write`, below), and a second commit `Release x.y.z: record its control files`.

It checks first and changes nothing, with one line `release: <reason>. Nothing was changed.`, when: the repository is not the starter (`FACTORY_CHANGELOG_RULE=required` in `.factory/config.env`); a file is changed or not tracked; the tag `vx.y.z` exists here or on `origin`; the version is not `x.y.z` or not above the last one (`factory/VERSION` and both changelogs); `README.md` or `docs/STATUS.md` has no single `Version x.y.z.` line; an install golden does not say the version of `factory/VERSION` once; neither changelog has anything to release; `STEP` is missing where `STEP_RECORD=on`. The commits run the pre-commit hook as usual. It pushes nothing. `make release` is for the starter itself: a project (set-up, `make new-project` and the installer leave `FACTORY_CHANGELOG_RULE` empty) releases its own versions with `make changelog-release` and the release job by hand, and never changes `factory/VERSION`.

### 2. The release pull request

Push the branch and open a pull request with a title that starts with `Release x.y.z`. It runs the full check like every pull request, with no shortcut: the release commit changes files the tests read (the goldens, `factory/VERSION`, the record). The macOS job of `setup-check` also runs on it (it reads the title, and the pull request starts the workflow because it changes `factory/VERSION`) when the repository variable `CI_MACOS` is `release` or `on`; the job is off by default, and the starter's own repository leaves it off (a person tests on a Mac instead, below). Its job `person` runs on it too (in the starter, not from a fork): `./factory-setup --new` from a test tag as a person's machine runs it, through the first push, with a fake GitHub. Both of its runs (`kit-dropped` and `kit-kept`) must be green, not skipped, before the merge: no rule on the branch makes them required. See [the-gate.md](the-gate.md). Merge it when it is green.

The same jobs run every night at 03:00 UTC (issue #441). When the nightly run of `person` or of the Linux job fails (or runs out of time), the job `nightly-issue` of `setup-check` opens one starter issue, `The nightly set-up check failed`, that links the run and names the failed jobs and steps. While that issue is open, each later failure adds a comment to it instead of a second issue. It runs only on the schedule and by hand ("Run workflow", to test it), only in the starter's own repository, never on a pull request or in a fork; it alone may write, and only issues, on GitHub's own machine (`ubuntu-24.04`, never `CI_RUNNER`), and it checks out no code. A cancelled nightly run counts too, so it also opens or comments on the issue, even when the run was not a break: one cancelled by hand, or one whose `person` jobs a "Run workflow" on `main` cancelled (the two share a concurrency group); a `cancelled` entry may be such a superseded run. Before a release, look for that issue: an open one is a break a customer's set-up would hit. Close it when a nightly run is green again.

### 2b. A person's set-up on macOS and on Linux

CI runs as CI on GitHub's machines: it writes no pass stamp, and its macOS job is off unless `CI_MACOS` turns it on. The job `person` of `setup-check` runs set-up as a person on Linux, with a fake GitHub, so it cannot show the first CI run of a real repository or a real sign-in. Before the merge, a person runs set-up once on a Mac and once on a Linux machine, from a test tag on the release branch's head (`vx.y.z-rc1`, no GitHub release, so no one else gets it), through the first push:

```
gh repo clone <owner>/<starter> test-x.y.z -- --branch vx.y.z-rc1
cd test-x.y.z
./factory-setup --new <a new project name>
```

Set-up says `Starting from the test tag vx.y.z-rc1` and makes the first commit from it: the tag's commit is the starter's, though not on its `main`, because the starter repository has the tag on that commit (issue #422). A tag made by hand, or an own commit on top of the tag, stops at "First commit" as an own commit on `main` does.

Merge only when both reach the end. A failure is fixed on the branch and tested again from `vx.y.z-rc2`.

### 3. The release job tags and publishes

The release job (`.github/workflows/release.yml`, see [code-skeleton.md, "The release job"](code-skeleton.md#the-release-job)) starts by itself when `factory-check` of a push to `main` completes, where the repository variable `FACTORY_RELEASE` is `on` (the starter's own repository sets it: `gh variable set FACTORY_RELEASE --body on`). It releases only when the commit changes `factory/VERSION` (or the record) against its first parent and its version has no tag yet, and only when that run of `factory-check` on `main` ended in success. Then it runs `release_tree.py --check` on that exact commit, asks GitHub that every `factory-check` run of the commit is green and that the tag is new, tags `vx.y.z` on the commit (a lightweight tag) and creates the GitHub release `vx.y.z` with the notes `## Product` and `## Factory`: the version's sections of `CHANGELOG.md` and `factory/CHANGELOG.md` (`No change.` when the product has none). A red run, or none, means no tag, and the job's line says why. A commit that does not change the version releases nothing, in one line.

It always runs on GitHub's own machine (`ubuntu-24.04`, which has the `gh` command), also where `CI_RUNNER` names a runner of your own: the write token never reaches a machine that also runs pull requests' code, and no one installs `gh` for it. Each commit has its own run (the concurrency group `release-<commit>`), so a newer push to `main` never cancels a release run that waits for the runner. A red `factory-check` run on the merge that is run again and passes starts the job again by itself. A person can also start it by hand on `main` (`workflow_dispatch`): it releases `main`'s HEAD, and only when that commit itself changes `factory/VERSION` (or the record); otherwise it says `<commit> (main's HEAD) does not change factory/VERSION: no release` and tags nothing. It never tags the version on another commit. To release an earlier release commit after `main` moved, re-run that commit's own release run (the Actions page, "Re-run jobs"): a re-run keeps its commit.

**If main moved.** The release records its control files (`factory/`, `.github/`, `AGENTS.md`, `Makefile` and the rest of the guard's list, except `.factory/config.env` and `CODEOWNERS`, which set-up writes) in `factory/RELEASE_TREE`: one line, `<version> <hash>`. A new project's first push compares its own control files with it, and when they are the release's, runs only the factory tests that read the project's settings (see [the-gate.md](the-gate.md#settings), `FACTORY_TESTS`). The record does not count itself, so committing it changes nothing it describes. If another pull request that changed a control file was merged into `main` after the release branch was made, the record no longer fits the merged commit: the job says `factory/RELEASE_TREE does not fit <commit>` and does not tag. Write the record again on the merged commit: a branch from `main`, `python3 factory/scripts/release_tree.py --write`, commit the file, a pull request, merge. That merge changes the record, so the job runs again on it and releases.

### By hand

When the job cannot run, the same steps by hand:

```
make release VERSION=x.y.z [STEP=<step>, only where STEP_RECORD=on]   # or each step of section 1 yourself
# open a pull request with the title "Release x.y.z" and merge it
python3 factory/scripts/release_tree.py --check <the merged commit on main>
git tag vx.y.z <the merged commit on main>
git push origin vx.y.z
# the notes, as the job builds them: "## Product" and the section x.y.z of CHANGELOG.md, then
# "## Factory" and the section x.y.z of factory/CHANGELOG.md (a project leaves out --factory on
# and gets the product section alone); --sha <commit> reads another commit than HEAD
python3 factory/scripts/release_plan.py --notes-of x.y.z --factory on > /tmp/notes-x.y.z.md
gh release create vx.y.z --title vx.y.z --notes-file /tmp/notes-x.y.z.md
```

The job also checks that `factory-check` passed on that commit, that the tag is new, and (for a release of the factory) that `factory/RELEASE_TREE` fits the commit. By hand, you check all three yourself.

A standing release pull request, kept up to date as pull requests merge (in the style of release-please), is not built: the entries are files that `make release` moves in one step, so such a pull request would only save that one command and would conflict with every merge.

## A mirror (optional)

A team that shares through a second repository can use `factory/scripts/release_push.sh`. The starter does not use it. It sends only the checked commit as the mirror's `main`, and its tag. The owner runs it from inside a repository that holds the commit (for a folder source, that folder after `git fetch origin --tags`):

```
factory/scripts/release_push.sh <release-check log> <mirror url>
```

It uses the repository of the folder it runs in. It reads the log's commit, tag, date and result, and refuses with one line `release-push: refused: <reason>`, pushing nothing, when:

- the result is not `pass`, or the log is not from today (UTC);
- the tag line is `none` or `ambiguous` (each release is tagged `v*`, then checked);
- the commit is not in the repository, or the tag no longer points at it;
- the mirror's `main` exists and is not an ancestor of the commit.

Otherwise it pushes that commit as the mirror's `main` and that tag, in one atomic push, never with force and never with other tags (`--no-follow-tags`), and prints `pushed <commit> <tag>`. Because the mirror's `main` only moves forward, a project that copied the release can take the next one by merge. Other branches and tags are never pushed. The tag must start with `v`, and a mirror value that starts with `-` is refused.

Run inside the starter (or a worktree of it), the push first runs the repository's own `pre-push` hook: its fast stage (`PRE_PUSH_STAGE`, see the-gate.md), or nothing when `make check` already passed on that exact commit. A failing gate shows only as `refused: git push failed`; run `make check` to see why.

## What it does not see

Issues, pull requests, comments and GitHub release notes; images; recordings. Text that is not UTF-8 (UTF-16) or that sits inside compressed files (zip, docx, image metadata) is not decoded. A person checks those by hand. The check itself makes no GitHub call, so with a folder as `SOURCE` it works while `gh` is signed out. With the default `SOURCE` (the `origin` URL) the clone contacts the git host, and your git credential helper may run (it can be `gh`).

On a large repository, steps 2 to 5 read the whole history and the lock files, so the time grows with them. Each step prints its time.
