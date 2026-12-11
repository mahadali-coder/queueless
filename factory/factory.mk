# The make targets of the factory layer. The project's own Makefile includes this file with one
# line: include factory/factory.mk
# The starter's Makefile includes it too, so these targets have one source.

SHELL := /bin/sh
UV_VERSION := 0.12.7

export PNPM_HOME := $(HOME)/.local/share/pnpm
export PATH := $(HOME)/.local/bin:$(PNPM_HOME):$(PNPM_HOME)/bin:$(PATH)

FACTORY_RUN := uv run --locked --project factory
# setup and doctor must start even when the lock file is out of date, so they can say so.
FACTORY_RUN_ANY_LOCK := uv run --frozen --project factory
PROGRESS_RANGE ?= origin/main..HEAD

# PROGRESS_RANGE and REPO are handed to the script through the environment, and the recipe
# names them as "$$NAME": the shell never reads what a person typed as code.
# `make` itself still reads a `$` in a value as its own syntax.
progress-check: export PROGRESS_RANGE := $(PROGRESS_RANGE)
readiness: export REPO := $(REPO)
context-files: export REPO := $(REPO)
changelog-release: export VERSION := $(VERSION)
changelog-release: export WHICH := $(if $(filter command line,$(origin WHICH)),$(WHICH),product)
release: export VERSION := $(VERSION)
# STEP, ISSUE and CO_AUTHOR count only from the command line, as for start.
release: export RELEASE_STEP := $(if $(filter command line,$(origin STEP)),$(STEP))
release: export RELEASE_ISSUE := $(if $(filter command line,$(origin ISSUE)),$(ISSUE))
release: export RELEASE_CO_AUTHOR := $(if $(filter command line,$(origin CO_AUTHOR)),$(CO_AUTHOR))
release-check: export DENYLIST := $(if $(filter command line,$(origin DENYLIST)),$(DENYLIST))
release-check: export SOURCE := $(if $(filter command line,$(origin SOURCE)),$(SOURCE))
release-check: export REF := $(if $(filter command line,$(origin REF)),$(REF))
release-check: export LOG := $(if $(filter command line,$(origin LOG)),$(LOG))
release-check: export TEST := $(if $(filter command line,$(origin TEST)),$(TEST))
start: export ISSUE := $(ISSUE)
start: export NAME := $(NAME)
# STEP counts only from the command line too; empty means none (a project, issue #333).
start: export START_STEP := $(if $(filter command line,$(origin STEP)),$(STEP))
start: export START_CO_AUTHOR := $(if $(filter command line,$(origin CO_AUTHOR)),$(CO_AUTHOR))
# BASE counts only from the command line, like ISSUE and NAME; otherwise main.
start: export START_BASE := $(if $(filter command line,$(origin BASE)),$(BASE),main)
# make next: WHY, FREE, N and HELP count only from the command line, like ISSUE and NAME.
next: export WHY := $(if $(filter command line,$(origin WHY)),$(WHY))
next: export FREE := $(if $(filter command line,$(origin FREE)),$(FREE))
next: export N := $(if $(filter command line,$(origin N)),$(N))
next: export HELP := $(if $(filter command line,$(origin HELP)),$(HELP))
# make models and make spec-review: PROFILE and PR count only from the command line too.
models: export PROFILE := $(if $(filter command line,$(origin PROFILE)),$(PROFILE))
spec-review: export PR := $(if $(filter command line,$(origin PR)),$(PR))

.PHONY: setup doctor check check-complete check-changed readiness context-files progress-check ai-tools-local
.PHONY: changelog-release release release-check start labels next remove-example specs-init
.PHONY: models spec-review drift

# The only install that is not read from factory/tools.yaml: uv runs everything else.
setup:
	@command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/$(UV_VERSION)/install.sh | sh
	@$(FACTORY_RUN_ANY_LOCK) python factory/scripts/install_tools.py

doctor:
	@$(FACTORY_RUN_ANY_LOCK) python factory/scripts/doctor.py

check:
	@factory/scripts/check.sh --full

# The complete stage: every gate part plus the global commands that are set. `make check` runs
# the changed stage. See docs/guides/the-gate.md, "Two stages".
check-complete:
	@factory/scripts/check.sh --full --stage complete

# Fast feedback while working (issue #401): lint, type check and the secret scan of what changed
# since the base (CHECK_BASE, else BASE_REF) and on disk, then only the tests the change can
# affect (factory/scripts/affected_tests.py). It never replaces `make check`: CI runs every test.
check-changed:
	@factory/scripts/check.sh --quick
	@$(FACTORY_RUN_ANY_LOCK) python factory/scripts/affected_tests.py

progress-check:
	@$(FACTORY_RUN) python factory/scripts/progress_check.py --range "$$PROGRESS_RANGE"

# Moves every entry file of changelog.d/ (WHICH=factory: factory/changelog.d/) under a new
# heading `## <VERSION> - <today>` in CHANGELOG.md (factory/CHANGELOG.md), in the order of the
# file names, and deletes the files. Nothing is committed. See docs/guides/code-skeleton.md.
# make changelog-release VERSION=x.y.z [WHICH=product|factory]
# VERSION and WHICH must be given on the command line, as for readiness.
changelog-release:
	@test "$(origin VERSION)" = "command line" || { echo "changelog-release: give the version on the command line: make changelog-release VERSION=x.y.z [WHICH=factory]" >&2; exit 2; }
	@$(FACTORY_RUN) python factory/scripts/changelog_release.py --version "$$VERSION" --which "$$WHICH"

# Prepares a release of the starter in one command (issue #406): both changelog-release runs,
# factory/VERSION, the "Version x.y.z." lines of README.md and docs/STATUS.md, the install
# goldens, the step file (STEP_RECORD=on), one commit, then factory/RELEASE_TREE and a second
# commit. It refuses, changing nothing, on a dirty tree, an existing tag or a version not above
# the last. It pushes nothing. See docs/guides/releasing.md.
# make release VERSION=x.y.z [STEP=<step>, only where STEP_RECORD=on] [ISSUE=<n>] [CO_AUTHOR="Name <address>"]
release:
	@test "$(origin VERSION)" = "command line" || { echo "release: give the version on the command line: make release VERSION=x.y.z [STEP=<step>, only where STEP_RECORD=on]" >&2; exit 2; }
	@$(FACTORY_RUN) python factory/scripts/release_prepare.py --version "$$VERSION" --step "$$RELEASE_STEP" --issue "$$RELEASE_ISSUE" --co-author "$$RELEASE_CO_AUTHOR"

# The readiness score of this repository, or of another one. Advice only: it changes nothing and
# is part of no check. It runs the tests of this repository. The tests of another repository run
# only when asked, because that runs its code.
# make readiness
# make readiness REPO=<folder> [RUN_TESTS=1]
# REPO and RUN_TESTS must be given on the command line: the same names in the environment do not
# count.
readiness:
	@$(FACTORY_RUN) python factory/scripts/readiness.py $(if $(filter command line,$(origin REPO)),--repo "$$REPO") $(if $(filter command line,$(origin RUN_TESTS)),--run-tests)

# A map in AGENTS.md and short context files for the folders of a large repository. It writes
# only new files and one map block, and commits nothing. See docs/guides/large-code-bases.md.
# make context-files [REPO=<folder>] [DRY_RUN=yes]
# REPO and DRY_RUN must be given on the command line, as for readiness.
context-files:
	@$(FACTORY_RUN) python factory/scripts/context_files.py $(if $(filter command line,$(origin REPO)),--repo "$$REPO") $(if $(filter command line,$(origin DRY_RUN)),--dry-run)

# Writes the files of the local-model tools on this machine: those of the tools in
# .factory/installed.json, or, with no record, those of every local-model tool. They are never
# committed. See docs/guides/choosing-a-setup.md.
ai-tools-local:
	@$(FACTORY_RUN) python factory/scripts/install_repo.py machine-files $(AI_TOOLS_ARGS)

# One exact commit, checked before it is shared: a fresh clone with full history, then every
# step (tracked files, licences, secrets, leaks, people and links, build, a new project). Any
# fail or "not run" fails it; nothing can be skipped. It makes no GitHub call.
# See docs/guides/releasing.md.
# make release-check DENYLIST=<path> [SOURCE=<git url or folder>] [REF=<tag or commit>]
#                    [LOG=<path>] [TEST="<command>"]
# The values count only from the command line, as for readiness.
release-check:
	@$(FACTORY_RUN) python factory/scripts/release_check.py --denylist "$$DENYLIST" --source "$$SOURCE" --ref "$$REF" --log "$$LOG" --test "$$TEST"

# Starts the work on an issue: the branch <n>-<short-name> from origin's main (or from origin's
# BASE, a long-lived way branch), one empty commit "Start #<n>" (a Co-Authored-By trailer only
# if CO_AUTHOR is given; with a Step line only where STEP_RECORD=on, the starter), and your
# own push (the pre-push gate runs). On that push CI moves the issue's card to In progress; on a
# personal account's board your own gh sign-in moves it, best effort (issue #407). Then the issue
# is assigned to you (and AGENT_LOGIN), best effort (issue #410). See
# docs/guides/issues-and-board.md.
# make start ISSUE=<n> NAME=<short-name> [STEP=<step>, only where STEP_RECORD=on] [BASE=<branch>]
#            [CO_AUTHOR="Name <address>"]
# It ends with the next step: open your AI tool in this folder, on the new branch.
# ISSUE and NAME must be given on the command line, and STEP too where STEP_RECORD=on: the same
# names in the environment do not count.
start:
	@test "$(origin ISSUE)" = "command line" && test "$(origin NAME)" = "command line" || { echo "start: give both on the command line: make start ISSUE=<n> NAME=<short-name> [STEP=<step>, only where STEP_RECORD=on] [BASE=<branch>] [CO_AUTHOR=<who>]" >&2; exit 2; }
	@$(FACTORY_RUN) python factory/scripts/start_work.py --issue="$$ISSUE" --name="$$NAME" --step="$$START_STEP" --base="$$START_BASE" $(if $(filter command line,$(origin CO_AUTHOR)),--co-author="$$START_CO_AUTHOR")
	@$(FACTORY_RUN) python factory/scripts/board_personal.py card --issue="$$ISSUE"
	@$(FACTORY_RUN) python factory/scripts/issue_assignees.py assign --issue="$$ISSUE" || true

# Creates the labels the factory reads, once per repository (the person's own gh).
labels:
	@factory/scripts/labels.sh

# Takes the next approved task: shows the oldest ready issue, asks y/n, claims it, makes a
# worktree beside this checkout, starts the branch and starts Claude Code there. See
# docs/guides/next.md.
# make next [N=<n>] [WHY=yes] [FREE=<n>] [HELP=yes]
next:
	@$(FACTORY_RUN) python factory/scripts/next_task.py --why="$$WHY" --free="$$FREE" --n="$$N" --show-help="$$HELP"

# Gets an existing project its first id-tagged specs: a new branch specs-init in a worktree, an
# agent writes the specs, one PR for the person to approve. See docs/guides/next.md.
specs-init:
	@$(FACTORY_RUN) python factory/scripts/specs_init.py

# Removes the example modules (examples/*/manifest.yaml) that a new project kept as a reference,
# once its first feature is in. The tree must be clean; it never commits; git is the undo.
remove-example:
	@$(FACTORY_RUN) python factory/scripts/remove_example.py

# The model profile (factory/profiles/). See docs/guides/local-models.md.
# make models                                the profile, the table in force, the lines that differ
# make models PROFILE=<frontier|hybrid|local>   lists the lines it would change, writes after a yes
#   A person runs it: .factory/config.env is a control file, so an agent's shell is refused.
models:
	@$(FACTORY_RUN) python factory/scripts/model_profiles.py

# The spec review and the drift check on this machine (SPEC_REVIEW_WHERE=machine in origin/main's
# .factory/config.env). See docs/guides/checkers.md, "On this machine".
# make spec-review PR=<n>    reviews pull request n and posts factory/spec-review on its head
# make drift                 the weekly drift check: drifts become from-drift issues
#   A person runs them in a terminal of their own: an agent's shell is refused. Only a login in
#   QUEUE_APPROVERS posts. The scripts, the prompts and the settings come from origin/main.
spec-review:
	@$(FACTORY_RUN) python factory/scripts/spec_review_machine.py review --pr "$$PR"

drift:
	@$(FACTORY_RUN) python factory/scripts/spec_review_machine.py drift
