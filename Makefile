include factory/factory.mk

# Next.js asks about usage data on its own. Switch it off, so nothing waits for a person.
export NEXT_TELEMETRY_DISABLED := 1

BACKEND_RUN := uv run --frozen --project backend

# FILE, REVIEWER and the others are handed to the script through the environment, and the
# recipe names them as "$$NAME": the shell never reads what a person typed as code.
# `make` itself still reads a `$` in a value as its own syntax.
eval-checkers: export REVIEWER := $(REVIEWER)
cross-check: export FILE := $(FILE)
new-project: export NAME := $(NAME)
gateway gateway-down gateway-check: export GATEWAY_PORT := $(GATEWAY_PORT)
trial: export TASK := $(TASK)
pr-events: export SINCE := $(SINCE)
event: export KIND := $(KIND)
event: export PR := $(PR)
event: export CAUSE := $(CAUSE)
logs-archive: export LOG_ARCHIVE_DIR := $(LOG_ARCHIVE_DIR)
logs-archive: export PRUNE := $(PRUNE)
logs-archive: export FROM_CI := $(FROM_CI)
logs-restore-test: export LOG_ARCHIVE_DIR := $(LOG_ARCHIVE_DIR)
usage-local: export ROLE := $(ROLE)
usage-local: export FILE := $(FILE)
job: export KIND := $(KIND)
job: export INPUT := $(INPUT)
job: export MARK := $(MARK)
eval-models: export MODELS := $(MODELS)
eval-models: export REPEATS := $(REPEATS)
report: export WEEK := $(WEEK)
report: export REPORT_DIR := $(REPORT_DIR)
report: export ROADMAP_FILE := $(ROADMAP_FILE)
report: export PR_EVENTS := $(PR_EVENTS)
report: export BILLING := $(BILLING)
report: export INFRA_COSTS_FILE := $(INFRA_COSTS_FILE)
budget: export BUDGET_DAY_USD := $(BUDGET_DAY_USD)
budget: export BUDGET_WEEK_USD := $(BUDGET_WEEK_USD)
budget: export RUN_MAX_USD := $(RUN_MAX_USD)
budget: export BILLING := $(BILLING)
# make user: only values given on the command line count (EMAIL is often set in a shell).
user: export NEW_USER_EMAIL := $(if $(filter command line,$(origin EMAIL)),$(EMAIL))
user: export NEW_USER_ROLE := $(if $(filter command line,$(origin ROLE)),$(ROLE))
user: export NEW_USER_PARENT := $(if $(filter command line,$(origin PARENT)),$(PARENT))
# The backend is no package (package = false): `python -m app.user` finds `app` only with
# backend/src on the path. A PYTHONPATH that is set already is kept, after it.
user: export PYTHONPATH := $(CURDIR)/backend/src$(if $(PYTHONPATH),:$(PYTHONPATH))

.PHONY: test-factory test dev api-client mutation eval-checkers eval-checkers-claude ai-tools compat acceptance trial compat-scorecard cross-check new-project board gateway gateway-down gateway-check pr-events event logs-archive logs-restore-test report budget routes job eval-models usage-local user proxy-check

test-factory:
	@$(FACTORY_RUN) pytest factory/tests -q

# The tests of the product parts named in PRODUCT_PARTS (.factory/config.env).
test:
	@$(FACTORY_RUN_ANY_LOCK) python factory/scripts/product_check.py test

# The backend (port 8000) and the frontend (port 3000), together. Ctrl-C stops both.
# make dev [API_PORT=<port>] [WEB_PORT=<port>]. It reads .env first; see factory/scripts/dev.sh.
dev:
	@factory/scripts/dev.sh

# Makes backend/openapi.json and frontend/lib/api/schema.d.ts again. Run it after a change of
# the API, and commit both files. `make check` fails while they are out of date.
api-client:
	@sh factory/scripts/api_client.sh

# The alert route must not pass the frontend's proxy: the built frontend is started and every
# spelling of /api/ops/alerts is tried against a fake backend. `make check` runs the same check
# (product_check.py); this runs it alone, on its own two free ports. It builds the frontend.
proxy-check:
	@$(FACTORY_RUN) python factory/scripts/proxy_check.py

# Changes the backend services in small ways (mutmut) and runs the backend tests on each
# change. A change that the tests do not notice "survived": it is listed. This is advice only
# and it never fails because of a survivor. It is part of no check. A weekly workflow runs it.
# With no function in the services it says so in one line and ends well.
mutation:
	@sh factory/scripts/mutation.sh

# Makes an account and prints its password once, alone on the last line. The project writes
# the command: backend/src/app/user.py, run as `python -m app.user` from the top folder. It
# reads NEW_USER_EMAIL, NEW_USER_ROLE and NEW_USER_PARENT. See docs/guides/code-skeleton.md.
# make user EMAIL=<email> [ROLE=<role>] [PARENT=<email>]
user:
	@test -n "$$NEW_USER_EMAIL" || { echo "user: give EMAIL on the command line: make user EMAIL=<email> [ROLE=<role>] [PARENT=<email>]" >&2; exit 2; }
	@test -f backend/src/app/user.py || { echo "user: this project has no user command yet. Add backend/src/app/user.py (see docs/guides/code-skeleton.md, make user)" >&2; exit 2; }
	@$(BACKEND_RUN) python -m app.user

# Checker tests. Advice only: never part of `make check`, never a required check.
# Options go in EVAL_ARGS, for example: make eval-checkers EVAL_ARGS=--heldout
# REVIEWER=<setup key>: the same cases through that setup's reviewer driver. Real runs of that
# tool, on your own sign-in: it says how many and asks first.
eval-checkers:
	@$(FACTORY_RUN) python factory/scripts/eval_checkers.py $(if $(REVIEWER),--reviewer "$$REVIEWER") $(EVAL_ARGS)

# The checker tests, with each checker run as its Claude Code agent. Spends tokens.
eval-checkers-claude:
	@EVAL_RUNNER_CMD='PYTHONPATH=factory/scripts uv run --frozen --project factory python factory/ai-tools/claude-code/cc_eval_runner.py' \
	EVAL_MODEL_LABEL='Claude Code agents; models in factory/validators/models.yaml' \
	$(FACTORY_RUN) python factory/scripts/eval_checkers.py $(EVAL_ARGS)

# A second reviewer reads the finished change, or one document. It only reads. It spends
# tokens of that reviewer, so it runs only when a person asks: never part of `make check`,
# and no workflow runs it. The reviewer is SECOND_REVIEWER in .factory/config.env.
# make cross-check                 the finished change, with the five checkers
# make cross-check FILE=<path>     one document: a spec, a plan, any text file
cross-check:
	@$(FACTORY_RUN) python factory/scripts/cross_check.py $(if $(FILE),--file "$$FILE") $(CROSS_CHECK_ARGS)

# Starts a real project: DELETES the example modules, renames the project, starts the changelog
# and the progress list again, and runs the gate. The tree must be clean; git is the undo.
# make new-project NAME=<name>
# make new-project NAME=<name> KEEP_EXAMPLES=1   keeps the example modules as a reference
# NAME must be given on the command line: a NAME in the environment (some shells set one) does
# not count. KEEP_EXAMPLES counts only from the command line too.
new-project:
	@test "$(origin NAME)" = "command line" || { echo "new-project: give the name on the command line: make new-project NAME=<name>" >&2; exit 2; }
	@$(FACTORY_RUN) python factory/scripts/new_project.py --name "$$NAME"$(if $(filter command line,$(origin KEEP_EXAMPLES)),$(if $(filter 1,$(KEEP_EXAMPLES)), --keep-examples))

# Makes or finds this repository's project board on GitHub, once. Uses your own `gh` sign-in
# (it needs the `project` scope) and prints what to do next. Running it twice changes nothing.
board:
	@$(FACTORY_RUN) python factory/scripts/board_setup.py

# Adds the pull request events that the log does not have yet. It asks the code host with `gh`.
# Advice only: without `gh` or an answer it prints one line and changes nothing.
# make pr-events [SINCE=<YYYY-MM-DD>]
pr-events:
	@$(FACTORY_RUN) python factory/scripts/pr_events.py $(if $(SINCE),--since "$$SINCE")

# An event that a person gives: an incident that came from a pull request, or a revert.
# make event KIND=incident_linked PR=<number> CAUSE=<number>|unknown
# make event KIND=reverted PR=<number>
event:
	@$(FACTORY_RUN) python factory/scripts/events.py add --pr "$$PR" $(if $(CAUSE),--cause "$$CAUSE") -- "$$KIND"

# Cleans the event log, adds it to the archive by week, reads it back, then takes lines older
# than LOG_KEEP_DAYS out of the local log. A person runs it: the guard keeps agents out of
# .factory/log/. Lists archive weeks older than ARCHIVE_KEEP_MONTHS; PRUNE=yes deletes them.
# FROM_CI=yes instead fetches with `gh` the events CI kept (the artifact factory-events) of the
# last 90 days, cleans them again and adds each run as <week>/ci-<run number>.jsonl.
# make logs-archive [LOG_ARCHIVE_DIR=<folder>] [PRUNE=yes] [FROM_CI=yes]
logs-archive:
	@$(FACTORY_RUN) python factory/scripts/logs_archive.py archive

# Reads every week of the archive back: its hash, and every line against the event format.
logs-restore-test:
	@$(FACTORY_RUN) python factory/scripts/logs_archive.py restore-test

# The weekly summary of the event log: delivery, reliability, initiatives, vigilance and
# efficiency. It runs `make pr-events` first (PR_EVENTS=no skips that and every `gh` call), then
# writes <REPORT_DIR>/<week>.md and nothing else. WEEK defaults to the last full ISO week (UTC).
# make report REPORT_DIR=<folder> [WEEK=2026-W42] [ROADMAP_FILE=<file>] [PR_EVENTS=no]
# BILLING (subscription|api) and INFRA_COSTS_FILE are settings of .factory/config.env.
report:
	@$(FACTORY_RUN) python factory/scripts/report.py

# Usage so far against the limits of .factory/config.env, one line for each period (UTC day,
# ISO week, and the limit of one run). The cost is the tool's own estimate at API prices.
# BUDGET_DAY_USD, BUDGET_WEEK_USD, RUN_MAX_USD and BILLING are settings. See docs/guides/events.md.
budget:
	@$(FACTORY_RUN) python factory/scripts/budget.py

# Writes the committed AI tool files from their sources: Claude Code's (.claude/) and Codex's
# (.agents/skills/, .codex/config.toml). See docs/guides/ai-tool-setup.md.
ai-tools:
	@PYTHONPATH=factory/scripts $(FACTORY_RUN) python factory/ai-tools/claude-code/cc_generate.py $(AI_TOOLS_ARGS)
	@PYTHONPATH=factory/scripts $(FACTORY_RUN) python factory/ai-tools/codex/cx_generate.py --committed $(AI_TOOLS_ARGS)

# Starts an AI tool for real, in throwaway copies. Spends tokens. Never part of `make check`.
# make compat                    Claude Code
# make compat TOOL=qwen-code     another setup; the list is in factory/ai-tools/setups.yaml
TOOL ?= claude-code
COMPAT_claude-code := claude-code/cc_compat.py
COMPAT_qwen-code := qwen-code/qc_compat.py
COMPAT_opencode := opencode/oc_compat.py
COMPAT_claude-code-local := claude-code/cc_local_compat.py
COMPAT_codex-local := codex/cx_compat.py
COMPAT_codex := codex/cx_frontier_compat.py
COMPAT_opencode-frontier := opencode/oc_frontier_compat.py
compat:
	@test -n "$(COMPAT_$(TOOL))" || { echo "compat: unknown setup '$(TOOL)'" >&2; exit 2; }
	@PYTHONPATH=factory/scripts $(FACTORY_RUN) python factory/ai-tools/$(COMPAT_$(TOOL))

# Five small real tasks and three more checks for one setup, each task in a throwaway clone.
# Starts the AI tool for real and spends tokens, like compat. Never part of `make check`.
# make trial TOOL=qwen-code                    writes .factory/reports/trial-qwen-code.json
# make trial TOOL=qwen-code TASK=<task id>     one task only (the ids: factory/evals/trial/)
# See docs/guides/local-models.md.
# TASK must be given on the command line: the same name in the environment does not count.
TRIAL_ARGS = $(if $(filter command line,$(origin TASK)),--task "$$TASK")
trial:
	@test -n "$(COMPAT_$(TOOL))" || { echo "trial: unknown setup '$(TOOL)'" >&2; exit 2; }
	@PYTHONPATH=factory/scripts $(FACTORY_RUN) python factory/ai-tools/$(COMPAT_$(TOOL)) trial $(TRIAL_ARGS)

# The five-point acceptance check of one setup, in a sample project installed from this starter.
# Starts the AI tool for real and spends tokens, like compat. Never part of `make check`.
# make acceptance TOOL=<setup>     writes .factory/reports/acceptance-<setup>.json
# make acceptance TOOL=<setup> KEEP=1   keeps the sample. See docs/guides/ai-tool-setup.md.
acceptance:
	@test -n "$(COMPAT_$(TOOL))" || { echo "acceptance: unknown setup '$(TOOL)'" >&2; exit 2; }
	@PYTHONPATH=factory/scripts $(FACTORY_RUN) python factory/ai-tools/$(COMPAT_$(TOOL)) acceptance

# One table from the saved results of `make compat`, for every setup. Starts no AI tool.
compat-scorecard:
	@$(FACTORY_RUN) python factory/scripts/compat_scorecard.py

# The gateway for local models (LiteLLM in Docker, on 127.0.0.1 only). It lets Claude Code and
# Codex use the models of .factory/local.env. See docs/guides/local-models.md.
# make gateway [GATEWAY_PORT=<port>]   start it; writes its files into .factory/gateway/
# make gateway-check                   asks each model one short question through it
# make gateway-down                    stops it
# GATEWAY_PORT must be given on the command line: the same name in the environment does not count.
GATEWAY_ARGS = $(if $(filter command line,$(origin GATEWAY_PORT)),--port "$$GATEWAY_PORT")
gateway:
	@$(FACTORY_RUN) python factory/scripts/gateway.py up $(GATEWAY_ARGS)

gateway-down:
	@$(FACTORY_RUN) python factory/scripts/gateway.py down $(GATEWAY_ARGS)

gateway-check:
	@$(FACTORY_RUN) python factory/scripts/gateway.py check $(GATEWAY_ARGS)

# Which model does which job. See docs/guides/local-models.md, "Which model does which job".
# make routes                                          the table in force: kind, level, model, cap
# make job KIND=<kind> INPUT=<file> [MARK=judgment]
#   runs one job at the level the fixed rules choose. Only a task whose issue a person labelled
#   routine runs below T4 (read with gh); any other job counts as judgment (T4). It may
#   start a local model or a frontier model (spends tokens, never above the level's cap).
routes:
	@$(FACTORY_RUN) python factory/scripts/routing.py routes

job:
	@$(FACTORY_RUN) python factory/scripts/routing.py job --kind "$$KIND" --input "$$INPUT" $(if $(MARK),--mark "$$MARK")

# One model_usage line for a Qwen Code run started by hand (qwen -p ... -o json > out.json):
# the role's tokens, at cost 0. See docs/guides/events.md, "The work of local models".
# make usage-local ROLE=<coding|fast> FILE=<the JSON output>
usage-local:
	@$(FACTORY_RUN) python factory/scripts/usage.py local --role="$$ROLE" --file="$$FILE"

# Which models can keep which kind of job. See docs/guides/local-models.md, "Compare the models".
# make eval-models [MODELS=coding,fast,sonnet] [REPEATS=3]   (a name may add @effort: fast@off)
#   runs the twenty tasks of factory/evals/models/ on each model, REPEATS times each, and writes
#   .factory/reports/models-scorecard.json. It starts local models and a frontier model for real
#   and spends tokens: a frontier run stops above COMPARE_CAP_USD (0.50). Not part of any check.
eval-models:
	@$(FACTORY_RUN) python factory/scripts/eval_models.py $(if $(MODELS),--models "$$MODELS") $(if $(REPEATS),--repeats "$$REPEATS")
