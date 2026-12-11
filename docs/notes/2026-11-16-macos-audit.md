# macOS audit, 2026-11-16

Phase 1 of the macOS work (#384, #385, #386, #382). Analysis only: no file of the repository was changed except this report. Main was at `97c0241`.

## Result in short

- `./install.sh` and `make doctor` pass on this Mac ("All tools are ready"). The machine already had every tool, so the install path on a clean Mac is still not tried.
- The factory suite: 129 failed tests and 3 errors, in 18 of 212 test files. All other files pass.
- Five causes explain all 132. One line of code (`install_repo.py:553`) explains 124 of them.
- Two of the five causes are real faults of the product on a Mac, not only of the tests: the installer refuses every project (cause 1), and set-up never runs `gh auth setup-git` (cause 4).
- #385 is confirmed by a probe on this disk; no test covers it today.

## The machine

| Item | Value |
|---|---|
| macOS | 27.0.1 (build 26A434) |
| Chip | Apple M1 Pro, arm64 |
| Filesystem | APFS, not case-sensitive (`makefile` opens `Makefile`) |
| git | 2.54.0 (Apple Git-157), `/usr/bin/git` |
| gh | 2.96.0 (Homebrew), protocol https |
| python3 | 3.12.2 on the path; the factory runs 3.13.14 through uv |
| uv | 0.12.7 |
| node | 26.10.0 (Homebrew) |
| pnpm | 10.28.2 (Homebrew) |
| bash | 3.2.57 (`/bin/bash`; `/bin/sh` is the same bash in POSIX mode) |
| make | GNU Make 3.81 |
| docker | 29.5.3 |
| gitleaks, osv-scanner | 8.30.1, 2.6.0 (from the installer, in `~/.local/bin`) |
| Not part of macOS | `timeout`, `flock`, `setsid`, `shellcheck`, and every GNU tool of Homebrew (`gsed`, `gdate`, `gstat`, `greadlink`, `ggrep`, `gmake`) |
| Homebrew | 7.0.11; no `coreutils`, `gnu-sed`, `grep` or `make` formula |

What the macOS commands refuse here: `stat -c` ("illegal option -- c"), `date -d`, `grep -P`, `sed --version`. What they accept: `readlink -f`, `cp -a`, `mktemp -d`, `pgrep -f`, `ps -o stat=`.

## How the tests were run

1. `uv run --project factory pytest factory/tests -q -x --maxfail=50 -p no:cacheprovider`, as asked. It was still running when this report was written (46 %, 6 failures), because the second run shared the machine.
2. Every test file on its own, four at a time (`pytest <file> -q -rfE --tb=short`). This gives every failure, not only the first 50. The sum of the file times is 2,498 s. The slowest files are the guard tests: `test_guard.py` 392 s, `test_guard_output_and_git.py` 218 s, `test_new_project.py` 129 s, `test_guard_approval.py` 114 s, `test_guard_secrets.py` 111 s.
3. Probes in a temp folder for causes 1, 3 and 5 and for #385.

## Causes

| # | Cause | Kind | Tests | Also a product fault? | Issue |
|---|---|---|---|---|---|
| 1 | Lowercase `makefile` is found where only `Makefile` exists | case-insensitive filesystem | 124 failed | Yes | #386 |
| 2 | `stat -c` in a test | GNU-only flag | 1 failed | No | #386 |
| 3 | `/bin/true` read as a program file | Linux-only path | 3 failed | No | #386 |
| 4 | Apple's git always has a credential helper | other (Apple git) | 1 failed | Yes | #384 |
| 5 | git's background maintenance races a local clone | wrong version (git 2.54) | 3 errors, not every run | Not seen | #386 |
| 6 | Root folder compared as text | case-insensitive filesystem | 0 (no test) | Yes | #385 |

### 1. Lowercase `makefile` (124 failed tests)

- Where: `factory/scripts/install_repo.py:553`, `_make_reads_first`: `(target / name).is_file()` for `GNUmakefile` and `makefile`. Used at `install_repo.py:633` and `:688`.
- What happens: the installer run on the plain fixture ends with exit 1 and `conflict Makefile: make reads makefile before Makefile. Add 'include factory/factory.mk' to makefile yourself`. The fixture has only `Makefile`.
- For a person: `factory/install` and `./factory-setup --existing` refuse every project on a Mac.
- Tests that fail, all through the installer:

| File | Failed |
|---|---|
| `test_install_upgrade.py` | 38 |
| `test_install_conflicts.py` | 20 |
| `test_install_repo.py` | 19 |
| `test_install_safety.py` | 11 |
| `test_acceptance.py` | 6 |
| `test_install_large_repo.py` | 6 |
| `test_install_golden.py` | 5 |
| `test_one_file_per_change.py` | 5 |
| `test_next_install.py` | 4 |
| `test_install_links.py` | 3 |
| `test_install_review.py` | 3 |
| `test_install_hidden.py` | 2 |
| `test_install_gate.py` | 1 |
| `test_secret_settings.py` | 1 |

- Not checked: that each of the 124 has no second cause behind this one. A few of them test a real lowercase `makefile` beside `Makefile`, which cannot exist on this disk; those need a skip or a fake on a case-insensitive disk.
- Fix: read the folder's exact names (`os.listdir(target)`) and look for `GNUmakefile` and `makefile` in that list. Test for Linux CI: a fake listing, or `is_file` patched to ignore case, with only `Makefile` present. Then run the 14 files again on the Mac to find second causes.

### 2. `stat -c` (1 failed test)

- Where: `factory/tests/test_setup_new_project.py:459`.
- Fix: `stat.S_IMODE(os.stat(folder).st_mode) == 0o700`, as line 458 already does for the file.

### 3. `/bin/true` (3 failed tests)

- Where: `factory/tests/test_guard_output_and_git.py:843`, `:1081`, `:1214`. macOS has `/usr/bin/true`.
- Fix: one helper that reads `shutil.which("true")`.

### 4. Apple's git always has a credential helper (1 failed test, and a set-up fault)

- Where: `factory/setup/machine.py:67-74` (`_has_helper`, `_push_done`); the test is `factory/tests/test_setup_machine.py:111`.
- What happens: Apple's git reads `/Applications/Xcode.app/Contents/Developer/usr/share/git-core/gitconfig`, which sets `credential.helper=osxkeychain`. The test sets `GIT_CONFIG_SYSTEM` to an empty file (`test_setup_machine.py:22-23`), and Apple's git still reads that file.
- For a person: on a Mac the stage "git sign-in for pushes" always counts as done, so `gh auth setup-git` never runs. A first push over https then asks the keychain, not `gh`. Not tried here: what a Mac with no GitHub entry in its keychain shows at the first push.
- Fix: the stage is done only when a helper for `https://github.com` is gh's own (`gh auth git-credential`). The test sets `GIT_CONFIG_NOSYSTEM=1` and gets a second case: a system helper that is not gh's does not count.

### 5. git's background maintenance races a local clone (3 errors)

- Where: `factory/tests/test_setup_fresh_history.py:404` (the fixture `real_fresh`), with the helper `factory/tests/setup_fakes.py:43`.
- What happens: git 2.54 packs the new objects in the background right after a commit. A `git clone` of that folder, started at once, copies loose objects that vanish under it: `fatal: failed to copy file to '.../objects/4a/...'` or `unable to read tree`. In a probe with 1,500 files the default failed 1 time in 3; with `-c maintenance.auto=false` on the commit, 0 in 3, and the loose objects stayed.
- This comes from the git version, not from macOS. A Linux machine with a new git will show it too. Ubuntu 24.04 has an older git.
- The same pattern (commit, then a plain local clone) is in `test_start_work.py:36,48`, `test_specs_init.py:30`, `test_leftover_worktree.py:30`, `test_check_pre_push.py:23`, `test_spec_review_machine.py:62`, `test_setup_first_push.py:435,494`. They passed in this run; they can fail in another.
- The scripts are safe: `release_check.py:153,546` clone with `--no-hardlinks`, and `check.py:272`, `release_check.py:343` and `compat_core.py:61` use `--shared`.
- Fix: switch the maintenance off for every git call of the tests, in one place (`factory/tests/conftest.py` sets `GIT_CONFIG_COUNT=1`, `GIT_CONFIG_KEY_0=maintenance.auto`, `GIT_CONFIG_VALUE_0=false`). Several helpers drop `GIT_*` variables (`install_helpers.py:22`), so those need the same value.

### 6. The root folder compared as text (#385; no test fails)

- Where: `factory/scripts/new_project.py:266`: `Path(top).resolve() != root.resolve()`.
- Probe on this disk: for a folder `MyDemoProject` reached as `mydemoproject`, `resolve()` keeps `mydemoproject`, git reports `.../MyDemoProject`, the two differ as text, and `samefile` says they are one folder. So the reset stops with "is not the top of the git work tree".
- The log line of the failed run (the first acceptance point of #385) was not to be had for this audit, so that point is still open. The probe above stands in for it.
- The same pattern elsewhere:

| Place | Compares |
|---|---|
| `factory/scripts/install_repo.py:495` | git's top with the target |
| `factory/scripts/install_repo.py:498` | the target with the starter |
| `factory/scripts/check.py:765` | the gate folder with the root |
| `factory/scripts/leftover_worktree.py:51` | a worktree path of git with the wanted one |
| `factory/scripts/readiness.py:190` | the repository with the default root |
| `factory/ai-tools/claude-code/cc_hook.py:74` | the session folder with the root (`realpath` text) |
| `factory/scripts/new_project.py:89`, `:621`, `manifest.py:169`, `uninstall_machine.py:75` | "no link on the way" checks; they compare a path with itself resolved, so case cannot differ. No change needed |

- Fix: `samefile`, with `OSError` as "not the same". Tests for Linux CI: a symlinked alias of the folder is no problem; a real subfolder still is. `is_relative_to` checks (`logs_archive.py:819,911`, `events.py:82,142`, `usage.py:218`, `document_review.py:122`) have the same weakness when the root is typed in another case; `docs/guides/ai-tool-setup.md:92` already names it as not tested.

## Sweep of the scripts (code the tests do not reach too)

No GNU-only flag is used by a script that runs on a person's machine. Found:

| Place | What | Verdict |
|---|---|---|
| `factory/ai-tools/claude-code/hook.sh:24` | `readlink -f` | Works on this macOS (it ran for every command of this session). Fails before macOS 12.3 |
| `factory/tools.yaml:342` | `readlink -f` in the eval-framework check | Same |
| `factory/install-templates/factory-check.yml:62` | `cp -a` | CI only (Linux); macOS accepts it too |
| `factory/scripts/dev.sh` | `[[ =~ ]]`, no associative array | Written for bash 3.2; its tests pass here |
| `factory/tests/test_dev_script.py:47`, `test_reviewers.py:78` | `pgrep -f`, `ps -o stat=` | Both work here; tests pass |
| `factory/scripts/system_tools.py:106,170` | system packages only with `apt-get` | By design: on macOS it prints what is missing and stops |
| `factory/tools.yaml:382` | osv-scanner `darwin_arm64` only; gitleaks likewise | A Mac with an Intel chip gets a program it cannot run. No check of the chip |
| `factory/tools.yaml:29,47` | hint `xcode-select --install` for git and make | Correct for macOS |
| `install.sh`, `bootstrap.sh`, `factory-setup`, `Makefile`, `factory/factory.mk`, `.githooks/*` | plain `sh`; no `sed -i`, `date -d`, `timeout`, `flock`, `stat`, `grep -P` | Clean. GNU Make 3.81 reads both make files (the make tests pass) |

No lint rule or test finds a GNU-only flag today (#386, second point). Proposed: one test that reads every `*.sh`, the make files, the hooks and the `subprocess` calls of the tests for `stat -c`, `sed -i` without a suffix, `date -d`, `readlink -e`, `grep -P`, `timeout`, `flock`, `/bin/true`.

## The gate and the first push (#386, #382)

- `factory/scripts/check.py:110` (`run_command`) keeps a step's output until the step ends, so set-up can only print "still running: test" (`factory/setup/run.py:106`).
- `factory/setup/first_push.py:233` runs `git push`, and the pre-push hook runs the whole gate while the connection is open. This clone uses https, so the drop of an idle SSH connection could not be reproduced here.
- The factory suite is the long part. With cause 1 fixed it should pass on a Mac, but it still takes about as long as on Linux or longer (2,498 s as a sum of files here, four at a time). #382 (skip the unchanged factory suite on the first push) removes most of that time.

## Guides and README

| Place | What | Proposal |
|---|---|---|
| `README.md:18` | "A Linux machine (we use Ubuntu 24.04) with `sudo`" | Add macOS on Apple chips with Homebrew |
| `README.md:26` | `sudo apt-get install -y git curl gh` | Add the macOS line: `brew install git gh` (curl is part of macOS) |
| `README.md:77`, `docs/STATUS.md:13,19` | "the installer was not tried on macOS" | Say what was tried: this audit, then the fixes |
| `docs/guides/installing.md:43,134` | "Nothing of the installer was tried on macOS" | Same |
| `docs/guides/installing.md:19,21` | Browser packages, pnpm of `make setup` | Say that macOS needs no system packages; say whether a Homebrew pnpm and node are fine (they pass `make doctor` here) |
| `docs/guides/setup.md:105` | "Only Ubuntu 24.04 is..." | Update after the fixes |
| `docs/guides/code-skeleton.md:304`, `the-gate.md:465`, `local-models.md:233` | "Not verified ... on macOS" | Keep, or update what this work verifies |
| `docs/guides/ai-tool-setup.md:92` | Path case on macOS, "Not tested by us" | Update with the #385 fix |
| `docs/guides/ai-tool-setup.md:193-209`, `troubleshooting.md:12` | Codex on Ubuntu 24.04 (bubblewrap, AppArmor) | Already says Ubuntu; add "Linux only" |
| `docs/guides/checkers.md:216` | crontab line for the weekly check | Works on macOS (cron exists); say that macOS asks for Full Disk Access for cron, or say "Linux only". Not tried |
| `docs/guides/ci-runner.md` (whole guide), `the-gate.md:438-452` | A runner on Ubuntu with Docker, systemd service, `/home/<user>` | Already says Ubuntu; add "Linux only" at the top |
| `docs/guides/local-models.md:9` | `/home/you/project/...` | Example path; add the macOS form (`/Users/you/...`) or use `$HOME` |
| `docs/guides/installing.md:47,115` | `gh` from the project's apt source | Linux only; say that macOS uses `brew install gh` |
| `.github/workflows/setup-check.yml:123-130` | The macOS job is off (`CI_MACOS`) and runs on `macos-14` | #384 last point: run it on the release pull request |

## Not done, and why

- `./factory-setup --new` was not run: it needs a throwaway clone and GitHub repository, and a person to approve it first.
- The install on a clean Mac: this machine already had every tool, so `./install.sh` installed nothing.
- A try of the fixes in a scratch clone: the guard blocks git commands on another work tree (`git -C`), and it was not worked around. In phase 2 the worktrees are made with `git worktree add` from this checkout; if the guard blocks work there, a person starts the session in the worktree.

## Proposed order

1. #386 part 1: causes 1, 2, 3 and 5 and the GNU-flag test. The suite then passes on a Mac, which every later step needs.
2. #385: cause 6 (`samefile`), with the sweep.
3. #384: cause 4 (the credential helper), README and guides, the macOS CI job.
4. #382, then #386 part 2 (progress line, gate before the connection opens): they change the same first-push code, so one after the other.
