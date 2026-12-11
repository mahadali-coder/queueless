# One setup script for the factory starter: design

Date: 2026-11-04. Status: approved 2026-11-04.
Target repository: `factory-starter` (v1.0.2 at the time of writing).
Marks used: **(owner)** decided by the owner; **(builder's call)** decided while writing, open to change; **(pending)** waits for the owner.

## Acceptance points

- [ ] The design is in the starter as a spec, and the implementation plan is approved by a reviewer.
- [ ] New project: one run turns a starter clone into a project on GitHub on a fresh history (or, with `--keep-history`, the starter's history kept), first commit with no step ID (a project links its work by the issue number, issue #333), issue #1, labels, board (organisation accounts), and a green first CI run.
- [ ] Existing repository: one run installs the factory on a branch (with the board files, templates and `make board`), fills `config.env` with the person, handles the secret-scan baseline, `BASE_REF` and `REQUIRED_STEPS`, and opens the pull request.
- [ ] Update: one run detects how the project got the factory and updates it on a branch with a pull request.
- [ ] AI tool: sign-in and folder trust are checked, billing and limits asked, second-reviewer keys set; `make next` runs Claude Code through the gateway for `claude-code-local`.
- [ ] Production: one run over ssh sets up the app, the TLS proxy, OpenObserve and the watch, with no secret on a command line or the screen.
- [ ] Every one-time setting in the docs is asked, defaulted or named in the closing summary with the command that sets it later.
- [ ] A second run finds what is done and continues; the README "Start here" is: clone, then `./factory-setup`.

## Why

Starting a project from the starter today means reading four guides and typing about 20 commands by hand: `./install.sh`, `make new-project`, nine git steps to start a new history, then the board set-up in `issues-and-board.md`, and settings scattered over `.factory/config.env` and other guides. The owner tried it and got lost: "there is a lot of guideline, I'm confusing". Adding the factory to an existing repository (`factory/install`) and updating to a newer starter (`factory/install --upgrade`, or a git merge) are separate commands with their own guides.

The owner wants **one script for setting up a project (owner)**. A person runs it, answers a few questions, and is done. After that the daily work is in the AI tool: write or approve issues, run `make next`, review and merge.

## Goals

1. One entry point, `./factory-setup`, run from a clone of the starter. It asks which of these you want:
   - **New project**: turn this clone into your own product.
   - **Add to an existing repository**: put the factory into a repository that was not made from the starter (a company's real repository, with its own CI, any language).
   - **Update**: bring a project to the newer starter it is run from. Only when a person runs it (owner).
   - **Production**: set up the host the project runs on (app, proxy, OpenObserve, the watch). Also `--add production`.
   - **Extras**, each on its own and also offered at the end of a path: a self-hosted CI runner (`--add runner`), branch protection (`--add protection`), large-repository gate parts (`--add parts`), joining as a teammate (`--join`), renewing the board token (`--renew-board-token`), changing the AI tool (`--ai`).
2. Every step that a script can do, the script does. The person types no command from a guide during set-up.
3. Where only a person can act (a browser sign-in, trusting a folder in the AI tool, making a token, an org owner's approval, one click on the board), the script says exactly what to do, gives the link, waits, and checks it worked before going on.
4. The same script serves a developer trying it alone and a lead rolling it out to the team (owner).
5. It can be run again. A second run sees what is already done (from the real state of the repository, GitHub and the machine) and goes on from there. `./factory-setup` with no change to make prints "all set" and the next thing to do.
6. Its last lines say the one next thing to do.
7. Every one-time setting the docs describe, for development and for production, is either asked, set to a stated default, or named in the closing summary with the command that sets it later. None is silently left out.

## Non-goals

- No automatic update checks (owner).
- No deployer. The starter's deployer is not written yet (`deploy/deploy.py` is a placeholder). The production path starts the app from the Compose file the way `deploy/README.md` says to run it by hand; it does not add release automation.
- No support for projects made with GitHub's "use this template" button in Update.
- `make next` stays Claude Code only (with a Claude model or a local model through the gateway, see below). Codex is for sessions a person runs and for the second reviewer.
- No change to the safety rules of the gate, the hooks or `AGENTS.md`. The script never edits a control file through an agent: it is run by a person, and every control-file change it makes is shown and committed on a branch.

## Anti-goals (it fails even if it "works")

- It loses work: deletes a file, a branch or history that the person cannot get back.
- It writes to an existing `main` directly, force-pushes, or skips a hook or check to get through.
- It asks so many questions, or prints so much, that a newcomer is as lost as before. Defaults are offered for everything that has one; Enter takes the default.
- It puts a token or key on a command line, in a tracked file, in shell history or on the screen. Secrets the host needs live only in files on the host with mode `600` (as the deploy guides say); secrets GitHub needs go to `gh secret set` on its standard input.
- It runs a destructive step the person did not see and agree to.
- It leaves the AI tool's guard silently off (an untrusted folder in Claude Code or Codex means the hooks do not run).

## Before any path: the machine

1. The tools of `install.sh`, first: `gh` is one of them, and the sign-in cannot be checked before it is there (issue #396). If missing, it offers to run `./install.sh` (with its own sudo questions; it installs `gh` from GitHub's own package source on Linux when it is missing or too old) and continues after.
2. `gh` signed in (`gh auth status`). When it is not, the script asks the person to run `gh auth login -s workflow,project` (the README and `setup.md` give the same command), so one sign-in has every scope and one browser approval is enough. If `GH_TOKEN` is set and its scopes cannot be read, say to unset it (the board step stops on it otherwise).
3. The `gh` sign-in has the scopes the chosen path needs: `workflow` (the existing-repo and update paths push changes under `.github/workflows/`; to be confirmed in a real run) and `project` for the board. Only an older sign-in that lacks one gets `gh auth refresh -s <scopes>` (browser), and the script checks again.

Then it asks the question of Goal 1. With `--new <name>`, `--existing <path>` or `--update <path>` it skips the question.

## The issue for the set-up work

The rule "an issue before any code, set-up work too" (AGENTS.md, tasks.md) holds here (builder's call):
- **New project**: right after the repository is created, the script opens issue #1 "Set up the project" (Task template, no step ID: issue #333), and the first commit says `Refs #1`.
- **Existing repository** and **Update**: the script asks for an issue number or offers to open one ("Add the factory" / "Update the factory to <version>"), and names the branch `<n>-factory-setup` / `<n>-factory-update`, as `make start` does. The pull request says `Closes #<n>`.

## Path 1: New project

1. Ask for the project name. The rule is `new_project.py`'s own (3 to 40 characters, a-z, digits, `-`, and none of the endings the deploy kit reserves: `-test`, `-proxy`, `-observe`). The script calls the same check, it does not copy it.
2. Run the `make new-project` reset. It prints every path it deletes, to the log. It asks nothing (#404): the example module stays as a reference for the first feature (owner, 5 Nov; `make remove-example` removes it later), said in one line. The clone starts from the latest release (#403: the README's lines find it with `gh release view`); `--new` says which release, or, on a clone that is not at a release, one line that every factory test then runs on the first push and how to clone the latest release. The reset runs without its gate: the first push checks the same files (`make check` before the push, #386), so the checks run once.
3. **A fresh history by default (owner, 5 Nov, issue #318).** The first commit is the root of a new history (`git checkout --orphan`, `git add -A`, `git commit`, `git branch -M main`; no `git reset`, no `git clean`, no force push: the new repository's `main` is empty). `main` holds none of the starter's commits; updates come from the starter repository, the git remote `starter`, so `git show starter/main:<path>` still works. The starter's step IDs and the comment line above them leave `progress/step-index.txt`, and its step files leave `progress/steps/` (their commits are not in this history). The first commit adds `.factory/installed.json`, written by the installer's own plan as after an install of this starter at this commit (every tool the starter has, no CODEOWNERS block), so a later update is `factory/install --upgrade` (`upgrade.md`, "A project made with ./factory-setup"). The answer (`history` = fresh or kept) is saved in the answers file; a second run never asks and never re-roots. Before the commit, HEAD and the branch `main` (which the new root replaces, even when HEAD is another branch, issue #430) must hold only the starter's commits (else set-up stops and changes nothing: a fresh history would leave work out), and a run resumed between the new root's commit and its name checks `main` again before it renames (a test tag on `main` counts only when the starter repository has that tag on that commit); a clone of a release branch's test tag `v<x.y.z>-rc<n>` counts as the starter's when HEAD is that commit and the starter repository has the tag on it (issue #422, `releasing.md` "2b").
   **`--keep-history`** keeps the earlier way: no orphan branch, the first commit on top of the starter's history, a later update by a plain `git merge` of the newer starter. The starter's step IDs stay below the comment line in `progress/step-index.txt` (the reset already does this); the script checks that line is intact before the first push, because a whole-history check fails without it. Either way `origin` will be the new repository.
4. The script fills in what the reset leaves as starter text (builder's call):
   - `CODEOWNERS`: every `@<starter owner>` becomes the owner handle: on a personal account the person's own login, said in one line; on an organization asked, Enter for the person's login (#404). It runs after the repository is made, as it needs the owner type. (Today `new_project.py` does not touch it, so every control-file pull request would ask the starter's owner.)
   - `deploy/service.yaml`: the `owner` and `alert_owner` placeholders get the same handle.
   - `README.md`: a short stub with the project name and "how to run" (`make dev`, `make test`), replacing the starter's text below line 1.
   - `docs/`: copies the three files of `docs/template/` (architecture, developer guide, user guide) into `docs/`, with `<fill in>` left for a person; the summary lists them.
   - `LICENSE`: the starter's says "All rights reserved, no licence granted". The script asks nothing (#404): "Copyright <year> <holder>. All rights reserved.", the holder being `git config user.name` on a personal account, or the organization's name (`gh api orgs/<org>`, else its login); one line says how to change it (edit `LICENSE`). It never picks an open-source licence by itself.
   - `CHANGELOG.md`: the reset keeps the starter's released sections (1.0.0, ...). The script notes in the summary that the project's first release must use a version above the last one shown, or the starter's lines stay below a heading "Starter history" (builder to pick the one the changelog rule allows).
5. Ask: "Will you deploy this app to a server you run? (the Docker, deploy and monitoring files) [y/n, Enter = n]". On no, `deploy` is taken out of `PRODUCT_PARTS` so the gate does not test a kit nobody uses; the folder stays, and the answer can be changed later.
6. No step ID (issue #333): a project has no step record (`STEP_RECORD=off`, set by the reset), so the script asks for no step ID and writes no step file.
7. AI tool and model (section below), and the team settings (section below). Their tracked changes go into the same first commit.
8. Create the GitHub repository: "Create `<org or account>/<name>` as private? [y/n, Enter = y]" (`gh repo create`; the owner account is asked, defaulting to the person's own, #404). The name is looked up first: a taken name, or a no to an existing empty one, asks only "Another name for the repository (under <owner>):"; an empty line goes back to the owners. Set `origin`. Open issue #1 (above).
9. Commit everything once, with no question (#404): one commit, the root of the fresh history (with `--keep-history`: on top of the starter's history, on a `main` made at the release tag when the clone has no branch), `Refs #1`, and no `Step:` line. The person sees the message, and the file list (with a fresh history: "<N> files, the whole project"). A path the set-up did not change is refused in both cases: the changes are read against the starter's commit before the new root is made.
10. Push `main` to the new, empty repository. `origin/main` does not exist before this push; the script gives the gate an empty base for this one push (today's `CHECK_BASE=`) and every `make check` it runs after `origin` changed, and the person never sees it. This is the one direct push to `main` it makes (builder's call): the repository is empty, so nothing is overwritten.
11. GitHub-side set-up (section below): labels, board, repository variables.
12. Watch the first CI run on `main` (`gh run watch`) and report it. **Not verified today:** a whole-history check on GitHub, of a fresh history or (with `--keep-history`) a kept one. The first real run of the script is that test; the docs keep the "not verified" note until it passes.

A new project has no "keep it local" choice: `make next` needs the GitHub repository. If the person says no in step 8, the script stops after the local commit and says the repository is still to do; a second run continues there.

## Path 2: Add to an existing repository

1. Ask for the path. It must be a clean git tree at its top folder; otherwise say so and stop (no `--allow-dirty` for a newcomer). A `factory/` folder of the project's own: say what to move, and stop.
2. Read the default branch (`gh repo view --json defaultBranchRef`). If it is not `main`, the script sets `BASE_REF=origin/<branch>` and says that CI on another branch name is not verified.
3. If the remote has no default branch yet, push it first (the pre-push hook needs `origin/<branch>`), after a yes.
4. The issue and the branch (above).
5. Run `factory/install --dry-run` and show a short summary: files created, shared files that get a factory block, refusals. On yes, run it for real with `--tool` from the AI section and `--owner` from the team settings. `hidden <path>`: offer to add the printed `.gitignore` lines outside the factory block (yes each). `<file>.new` conflicts: list them and stop at the end for a person to merge.
6. `.factory/config.env`, the step commands: for each, show the installer's guess and ask `Use "npm run lint"? [Y/n/type your own]`. A guess is never written without a yes. If the person has no command for a step, offer "take `<step>` out of `REQUIRED_STEPS`?" (a required step with an empty command fails the gate).
7. Other settings for an existing repository:
   - `ISSUE_LINK=required` (the installed template ships it empty): set it when the team uses issues and `make next` (asked as part of the team settings; default yes).
   - A large repository (tracked source lines above `GATE_PARTS_FROM_LINES`, about 100k): the script does not set `GATE_PARTS`; it prints the advice and points to `large-code-bases.md`, and offers `make context-files` (writes the `AGENTS.md` map and folder files with `<fill in>` rows; nothing committed by it).
8. Machine set-up **in the target repository**, not in the starter clone: `make setup` (git hooks, `.env`), `make ai-tools-local` for Codex or OpenCode, and the target's own `.factory/local.env` for a local model (or `FACTORY_LOCAL_ENV` pointing at one). `install.sh` is not copied into the target, so it cannot be the teammates' entry there.
9. `make doctor`, then `make check`. If **the secret scan** fails (likely on a real repository with test keys), the script shows each finding and offers, with a yes for each: an allowlist entry in `.factory/gitleaks.toml` for test folders, then a baseline (`check.sh --secret-baseline`) for the rest. Any other failing check: say which, and stop there (the branch keeps the work).
10. Commit on the branch (message shown; a `Step:` line only where `STEP_RECORD=on`; `Refs #<n>`).
11. The last question: **"Keep it local, or open a pull request for the team?"** Local: stop and print how to undo (delete the branch). Pull request: push, open it with `Closes #<n>`, print the link, then the GitHub-side set-up.

**Board and Task template in an installed repository (owner: extend the installer).** Today `factory/install` does not place the board workflows (`.github/workflows/board.yml`, `start.yml`), the issue template (`.github/ISSUE_TEMPLATE/task.md`), the pull request template, or the `make board` target. The installer is extended to place them (copied files, in the record, upgraded like the others), and `board` joins the targets of `factory/factory.mk`. The installer's tests and `installing-into-a-repo.md` grow with it. The gateway is not placed: a local model in an installed repository uses the gateway run from the starter clone, and the script sets `GATEWAY_CLAUDE_SETTINGS` in the target's `local.env` to the path it printed.

## Path 3: Update

1. Find out how the project got the factory: `.factory/installed.json` means installed; a commit shared with the remote `starter` (added if missing) means made from the starter; neither: "not supported yet", stop.
2. Show what is new: the `factory/CHANGELOG.md` and `CHANGELOG.md` sections between the project's version and this starter's, short.
3. Ask to go on. The issue and the branch (above). Then:
   - installed: `factory/install --upgrade`; list `<file>.new` conflicts; for each new setting the upgrade prints, offer to add it to `config.env` with its default (yes each);
   - made from the starter: merge the newest release tag `v<x.y.z>` (after `git fetch --tags starter`), not `starter/main`; settle the conflicts `upgrade.md` decides (example files deleted by the reset stay deleted, `README.md` and `CHANGELOG.md` keep the project's side); `FACTORY_CHANGELOG_RULE=required` arrives with the merge: ask once whether the project keeps it; `STEP_RECORD=on`, `CHANGELOG_RECORD=on` and `FACTORY_TESTS=always` (the starter's own values) arrive with it too in a project made before 1.0.5: ask once whether to set them to `off`, `off`, `when-changed`, the project values (yes by default); list the rest for a person and stop.
4. Run `make test-factory`, `make doctor`, `make check`.
5. The last question, as in path 2. It never updates `main` directly.

## Path 4: Production

`./factory-setup --add production`, or chosen from the menu, or offered at the end of path 1 when the person answered yes to the production kit. It needs the project's repository on GitHub and a host reachable over ssh. It follows `deploy/README.md`, `deploy/proxy/README.md`, `deploy/observe/README.md` and `deploy/watch/README.md`, and reuses their files and scripts (`apply.py`, the `.example` env files) rather than copying them.

Each step says what it will do on the host, asks, runs over ssh, checks, and prints its undo (from the guides). A second run sees what is done.

1. **The host.** Ask for the ssh target (`user@host`). Check: ssh works without a password prompt, Ubuntu, Docker with Compose v2.23.1 or newer, the user can run `docker` (rootless or the `docker` group), free disk at least `disk_free_min_gb` (5 GB), and a checkout of the project on the host (offer `git clone` with the person's own access; ask where, default `~/<service>`).
2. **Owners.** `owner` and `alert_owner` in `deploy/service.yaml` were filled in by path 1 (or are asked here for an installed repository that has the kit). Switches: `observe` (on/off, asked: "Use OpenObserve for logs and alerts? [y/n, Enter = y]"), `offsite` stays `off` until the person has an off-host backup command (asked; if yes, the command is written where `service.yaml` says), `deployer` stays `off`. These are tracked: the script commits them on a branch with an issue and opens a pull request, like path 2.
3. **The app's settings file** (`APP_ENV_FILE`), on the host, default `~/.config/<service>/app.env`, mode `600`, folder `700`: `APP_ENV=production`, `COOKIE_SECURE=true` (production refuses false; it needs the proxy), `DATABASE_PATH` (default from `.env.example`), `LOG_LEVEL` (default `info`), `OTEL_EXPORTER_OTLP_ENDPOINT` (empty until step 6). The ops tokens `OBSERVE_ALERT_TOKEN` and `FEEDBACK_READ_TOKEN` are made on the host (`openssl rand -hex 32`, two different values) and written straight into the file; they are never shown or sent back, except as said in step 7.
4. **Start the app** (by hand, as `deploy/README.md` says, until a deployer exists): build the two images on the host from the checkout at `origin/main` with `APP_TAG` = the commit's first 12 characters; first the test copy (`<service>-test`, port 3041, volume `<service>-test-data`), check `/health/live`, then production (`<service>`, port 3040 on `127.0.0.1`, volume `<service>-data`). `APP_NAME`, `APP_VOLUME`, `APP_PORT`, `APP_BIND` are set from `service.yaml`; the person is asked only to change a port that is taken. The script prints the commands it ran, so a person can run the next release the same way, and names `make release-check` and `releasing.md`.
5. **The TLS proxy.** Ask the site address (`SITE_ADDRESS`) and the certificate source: `acme` (public; the script checks that the name resolves to the host and that ports 80 and 443 are reachable, and says what to open if not) or `internal` (private network; the script says that the watch then needs a self-hosted runner, and offers `--add runner`). Rootless Docker that cannot bind 80/443: say to ask the administrator, or set `PROXY_HTTP_PORT` / `PROXY_HTTPS_PORT` and forward. Write `~/.config/<service>/proxy.env` (mode `600`) from `proxy.env.example` with `APP_NAME`, `SITE_ADDRESS`, `TLS_ISSUER`, then `up -d` as the guide says, and check `https://<site>/api/health/ready`. The undo is `stop`; the script never runs `down -v`.
6. **OpenObserve** (when `observe` is on), the guide's five owner steps:
   - `observe.env` and `reader.env` from their examples in `~/.config/<service>-observe/` (folder `700`, files `600`). The script makes `ZO_ROOT_USER_PASSWORD` on the host, meeting the rule (8 to 128 characters with a lowercase, an uppercase, a digit and `-` or `_`; only letters, digits, `-`, `_`). It asks the root email and a new address for `OBSERVE_INGEST_USER` (never the root one), sets `OBSERVE_APP_NETWORK=<service>_default` and `OBSERVE_VOLUME=<service>-observe-data`, the same `OBSERVE_ALERT_TOKEN` as the app's, cache sizes at the example's defaults, and leaves `OBSERVE_INGEST_PASSWORD` empty;
   - the first `up -d` from `git archive` (the checkout is not changed); check `openobserve` is up on `127.0.0.1:5080` only;
   - `apply.py` with `--service <service> --stream app`; check each line says `created` or `same`;
   - the app's settings: add `OBSERVE_ALERT_TOKEN`, `OTEL_EXPORTER_OTLP_ENDPOINT=http://openobserve:5080/api/default`, and copy `OBSERVE_INGEST_USER` / `OBSERVE_INGEST_PASSWORD` with the guide's `grep ... >>` (after checking the lines are not there yet), then restart production so the values count;
   - print the tunnel command for the web page (`ssh -L 5080:127.0.0.1:5080 <host>`, then `http://localhost:5080`, log in as root) and say where the root password is (the host file), never the value;
   - say that `observe:no-data` may fire once in the first hour and clears by itself.
   When `observe` is off, the summary says the watch's observe checks do not run.
7. **The watch.** `make labels` (it makes `from-monitor` and `from-production`); `APP_FEEDBACK_URL` = `https://<site address>` (the frontend's address); `APP_FEEDBACK_TOKEN` = the host's `FEEDBACK_READ_TOKEN`, sent from the host file to `gh secret set` on its standard input over ssh, never shown; optional `APP_MODEL_URL`, `APP_MODEL_NAME`, `APP_MODEL_KEY` for the `fast` role (asked, Enter to skip; the key is pasted at `gh secret set`'s prompt); `ALERT_OWNER` = the `alert_owner` login; then `WATCH_ENABLED=yes` only after the pull request of step 2 is merged (the watch runs only on `main`). Then the probe run (`gh workflow run watch.yml -f probe=yes`) and its result.
8. **The first app user**: when the project has written `backend/src/app/user.py` (the starter has no accounts), offer `make user EMAIL=<email> ROLE=<role>`; otherwise the summary says it comes when the project adds accounts.
9. **Backups and the restore test**: the deployer does these; while it is off, the summary says so and that the watch's backup checks do not run.

The closing summary for production lists: the site address, the files on the host (paths only), what the watch checks, the release commands, and the undo of each step.

## Extras

Each runs on its own (`./factory-setup --add <name>`) and is offered at the end of the path where it fits.

- **Self-hosted runner** (`--add runner`), following `ci-runner.md`: ask the machine (local, or an ssh target) and the runner's user; check Ubuntu, Docker, 2 cores / 2 GB / 20 GB per runner. Get a registration token with `gh api -X POST repos/<r>/actions/runners/registration-token` (it lasts one hour; sent over ssh on standard input, never shown), download and check the runner, `config.sh` with a name (default `ci-1`), add the user to the `docker` group (sudo, asked), `svc.sh install` and `start`, write the `clean-workspace.sh` hook and the runner's `.env` line, and the MTU fix when the guide's check shows it is needed. More runners on one machine: asked ("How many? [1]"). Then `gh api` shows the runner idle, and the script sets `CI_RUNNER=self-hosted`. The release job never runs on it (it always runs on GitHub's machine, `releasing.md`), so `gh` is not needed there. Undo: the guide's "Remove a runner".
- **Branch protection** (`--add protection`): only on a public repository or a paid plan (checked with `gh api`; on GitHub Free private it says it is not possible and stops). Ask "one account or two?" and run `REVIEWS=0 factory/scripts/protect-main.sh` or `factory/scripts/protect-main.sh`; offer to make `factory-check` a required check after the first merge.
- **Board environment** (part of the board step, also `--add board-env`): on a public repository or a paid plan, step 4b of `issues-and-board.md` (environment `board` limited to the default branch, the secret moved into it, `BOARD_ENVIRONMENT=board`, the repository secret deleted, checked with `gh secret list --env board`).
- **Large-repository parts** (`--add parts`): count tracked source lines; propose `GATE_PARTS` and `PART_*` from the top folders, `GATE_ALL_PATHS`, and `COMPLETE_STAGE` for the nightly run, as `large-code-bases.md` describes; show the proposal, write it on a branch after a yes; run `make readiness` and show the score.
- **Architecture rules**: offer to start `docs/guides/architecture-rules.md` from its template with `<fill in>` rows, and set `ARCHITECTURE_RULES` when the file is not in the default place (the architecture checker warns until it is written). `SPEC_DIR`, `LINT_FILE_CMD`, `LINT_FILE_GLOB`: asked in path 2 with the installer's defaults.
- **Timing limits**: `UNIT_TEST_LIMIT_SECONDS` and `GATE_LIMIT_MINUTES` keep their defaults; the summary names them with `readiness.md`.
- **Join as a teammate** (`--join <path>`): for a person joining a project that already has the factory: the machine checks, the tools (`install.sh` in a starter project; `uv`, `make setup` and `make ai-tools-local` in an installed one), the team's AI setup from the project, sign-in, folder trust, the Codex sandbox fix when needed, `.factory/local.env` for a local model, `make doctor`. It changes no tracked file.
- **Renew the board token** (`--renew-board-token`): the token page link and permissions, then `gh secret set BOARD_TOKEN`, and the new expiry date.
- **Weekly review**: `REPORT_DIR`, `LOG_ARCHIVE_DIR`, `INFRA_COSTS_FILE` (asked in the team settings) and the habit of `make logs-archive` and `make report`, named in the summary with `weekly-review.md`.

## AI tool and model

Asked in paths 1 and 2, and on its own with `./factory-setup --ai`. One plain menu from `choosing-a-setup.md`:

1. **Claude Code, Claude model** (recommended; `claude-code`). Works with `make next`.
2. **Claude Code on your own local model** (`claude-code-local`, through the gateway). For code that must stay on your machines. Works with `make next` after this change (owner): today `next_task.py` runs plain `claude` and never reads `GATEWAY_CLAUDE_SETTINGS`, so it would use the cloud sign-in. `make next` is changed to read the machine's setup (`.factory/machine.json`) and, for `claude-code-local`, start Claude Code with `--settings <GATEWAY_CLAUDE_SETTINGS>`, check the gateway answers first (`make gateway-check`), and stop with one line if it does not. A test covers both setups. `next.md` says which setups `make next` runs.
3. **Codex** (`codex`). Sessions a person runs, and a second reviewer. Not `make next`.
4. **More** (`opencode`, `opencode-frontier`, `qwen-code`, `codex-local`), marked "tested less". `qwen-code` and `codex-local` exist only in a project made from the starter: `factory/install --tool` accepts `claude-code`, `codex`, `opencode`. In path 2 the menu shows only what the installer can place.

In path 2, `claude-code` is always installed, because `make next` needs it (builder's call).

**Billing and limits** (asked right after the tool, builder's call):
- "Claude account (subscription) or API key?" → `BILLING=subscription` or `api`.
- With an API key: "Daily and weekly spending limits in USD? (Enter to skip)" → `BUDGET_DAY_USD`, `BUDGET_WEEK_USD`, and `RUN_MAX_USD` per run. Each must be a number above 0. They ship empty (no limit), so the summary says plainly when they are left empty.

**Second reviewer** ("Add a reviewer from another model family? [y/n, Enter = n]"): on yes, ask which (Codex, or a local model) and set both keys the docs describe: `SECOND_REVIEWER` (and `SECOND_REVIEWER_MODEL` when asked) for `make cross-check`, and `CHECKER_VENDOR` for the security checker of `/validate`. The reviewer tool is installed and signed in on this machine too, with the same checks as the main tool.

**Code stays here**: when the person picks a local model because code must not leave, the script sets `CODE_MAY_LEAVE=no`.

**This machine** (in the project's folder: the starter clone for path 1, the target repository for path 2):
- Install the tool (`./install.sh --setup <key>` for path 1; the tool install plus `make ai-tools-local` for path 2).
- **Sign-in, checked**: `install.sh` today only prints a reminder. The script checks for real (Claude Code: its auth state, with a probe that spends no tokens if one exists; Codex: `codex login status`) and waits until it passes.
- **Trust the folder**: the person starts the tool once in the project (Claude Code, Codex TUI) and accepts the folder and its hooks. Until then the guard is off. The script asks the person to do it, then checks the hooks ran (the hook's trace or `make compat`-style check, builder to choose). Codex asks again after `make ai-tools-local` changes its hook file; the script says so. Whether `make next` worktrees need trust again: to be checked in the first real run.
- **Claude Code plugins** listed in `factory/ai-tools/claude-code.json`: install them if Claude Code allows it without the interactive prompt; otherwise print the `/plugin install` lines (builder to check).
- **Codex on Ubuntu 24.04**: detect `kernel.apparmor_restrict_unprivileged_userns=1`; show the three sudo commands from `ai-tool-setup.md` (bubblewrap, AppArmor profile), ask, run, check with `codex sandbox /bin/sh -lc 'echo ok'`. Never offer to change the sysctl.
- **OpenCode on a frontier model**: ask `OPENCODE_MODEL` (`<provider>/<model>`), write it in `config.env`; say where the provider key goes (the shell).
- **A local model**, in this order: Docker with compose usable without sudo (check `docker compose version` and the `docker` group; print the steps and that a new login is needed); `.factory/local.env` (server address, coding and fast model names, the fast URL; `LOCAL_PROVIDER` offered; the rest stay at their defaults); `LOCAL_API_KEY` goes in the shell, never a file; `make gateway`; take the printed path into `GATEWAY_CLAUDE_SETTINGS`; `make gateway-check`. If the check fails because the server listens only on 127.0.0.1, say so. For `codex-local`, ask the name of the person's Codex profile (`CODEX_PROFILE`) and check it exists; the docs do not say how to write it, so the script points to the Codex docs. With two local models, ask `LOCAL_FAMILY` and `LOCAL_FAST_FAMILY` for the checker report.
- It never asks for or stores an API key itself.

**Teammates** get the team's choice from the project. Their note says the exact steps for their path (below).

Changing it later: `./factory-setup --ai` again, on a branch with a pull request (the adapter files and `config.env` are control files).

## Team settings (tracked, committed with the set-up)

1. Owner handle for `CODEOWNERS` (path 1: rewrite the starter's lines; path 2: `factory/install --owner`). Also `deploy/service.yaml` owners in path 1.
2. `QUEUE_APPROVERS`: who may approve tasks for `make next` (default: the person running it). Empty means `make next` offers nothing, so the script does not allow empty here; it can be changed later.
3. `QUEUE_RISKS`: left at the default `risk-low risk-medium`, named in the summary.
4. `REPORT_DIR` and `LOG_ARCHIVE_DIR` for the weekly review and the event archive: offered with a default folder outside the repository (for example `~/factory-reports/<name>`), checked writable and not inside the repository; Enter to skip, and the summary says `make report` and `make logs-archive` stop until they are set. `INFRA_COSTS_FILE` is left empty and named.

## GitHub-side set-up (not in git; after the push or the pull request)

Each can be skipped and done later by running `./factory-setup` again.

1. **Labels**: `make labels`. Runs in every path that has a GitHub repository, also "keep it local" in path 2 (labels are not files).
2. **Board** (organization accounts), following `issues-and-board.md`:
   - scope `project` (from the machine step);
   - **org policy**: ask "Are you an owner of `<org>`?". If not, print who must do what at `github.com/organizations/<org>/settings/personal-access-tokens` (allow fine-grained tokens; approve the token if the org asks for approval), and warn that a token waiting for approval makes the `board` job red;
   - the token: print the token page link and the exact permissions (from `board_setup.py`, not copied), wait, then `gh secret set BOARD_TOKEN` with the token pasted at its prompt; check with `gh secret list`;
   - Step 4b (a `board` environment): only on a public repository or a paid plan, detected with `gh api`; offered, not forced; on GitHub Free skipped with one line;
   - `make board`; the script writes `BOARD_OWNER` and `BOARD_PROJECT` into `config.env` itself (path 1: before the first commit, so the order is board, then commit, then push; path 2: on the pull request's branch);
   - no click on the board's built-in workflows: the board workflow moves closed issues to Done itself (changed 5 Nov, issue #314);
   - path 2: offer to add every open issue to the board (`gh project item-add`), since older issues have no card;
   - after the first merge: offer to open a test issue and check its card appears in `Backlog`;
   - **the token expires in 90 days**: print the date and the renewal steps; `./factory-setup` again stores a new token.
   - Personal account (issue #407): the board is made with the person's own gh sign-in (`project` scope) and no token is asked for or stored; one line gives its URL. The set-up issue's card goes to `In progress`; `make start` and `make next` move a card to `In progress` with the person's sign-in (best effort, one line on a failure); GitHub's built-in workflows "Item closed" and "Pull request merged" set `Done`. Their state is read (the API cannot turn them on); one that is off is named with the page to click. A classic token (`repo`, `project`) as `BOARD_TOKEN` is optional and adds the CI moves and comments.
3. **Repository variables**:
   - `CI_MACOS`: not set and not asked (issue #395). The macOS job is off by default; a project's app runs and is tested on Linux. The starter turns it on with `CI_MACOS=release` (its release pull requests only); `on` also runs it on `main` and every night.
   - `delete_branch_on_merge` (#413): turned on with `gh repo edit <r> --delete-branch-on-merge` for a new or an existing repository, one line; without the admin right one line names the command for an admin and set-up goes on. `make doctor` notes when it is off.
   - `CI_RUNNER`: path 1 does not ask (#404): CI runs on GitHub's runners, one line names `./factory-setup --add runner`, and the summary lists it with the defaults. `--add runner` sets it when the person has a self-hosted runner and `gh api` shows it idle.
   - `SPEC_REVIEW_ENABLED=yes` and `DRIFT_ENABLED=yes` with the secrets `CHECKER_MODEL_URL`, `CHECKER_MODEL_NAME` (on `gh secret set`'s standard input) and `CHECKER_MODEL_KEY` (pasted at gh's prompt): the stage "Spec review in CI" (#360). It reads the Models stage's answer "Where does the spec review run?" (asked once, #404; default "off for now" while no checker model is set) and asks no yes/no; off, the summary says `./factory-setup --ai` turns it on.
4. **Organization Actions policy**: check `gh api repos/<r>/actions/permissions`; if Actions is off or limited to selected actions, say which actions the workflows need and who can allow them.
5. **Teammates**: offer to invite collaborators (`gh api` collaborators), with the note that anyone with push rights can read `BOARD_TOKEN` on GitHub Free.

## The closing summary

At most one screen:
- **Done**: what was set, one line each.
- **Waiting for you**: anything a person still has to do (a click, an approval, a merge, the docs to fill in).
- **Defaults, and what is not set yet** (#404): each default set-up took instead of a question (the example module, the owners, the licence holder, the CI runner, the spec review) with how to change it, then each item that was skipped, with the `./factory-setup --add <name>` that sets it (production, runner, protection, parts, architecture rules), the empty spending limits, the empty report folders, the board token's expiry date.
- **Note for teammates**, by path:
  - path 1: `gh repo clone <repo>`, then `./factory-setup --join .` (or `./install.sh --setup <team key>`, sign in, trust the folder), then `make next`.
  - path 2: from a clone of the starter, `./factory-setup --join <path to the project>` (it does the machine steps; `install.sh` is not in an installed repository).
- **Next**: "Tell the agent your idea, then say \"make it an issue\". Approve it (\"I approve #<n>\", then click, or add `ready-for-factory` on GitHub). Then `make next N=<n>`."

## Constraints

- Linux (Ubuntu 24.04) is the tested platform.
- It lives in the starter and is a factory-layer change: a starter issue first, a step file, a `factory/changelog.d/` entry, tests in `factory/tests/`, `make check` green.
- It reuses the commands and files that exist (`install.sh`, `new_project.py`, `factory/install`, `make labels`, `make board`, `board_setup.py`, `check.sh --secret-baseline`, `make context-files`, `protect-main.sh`, `apply.py`, the deploy `.example` files, the Compose files) rather than copying their logic or their lists (the name rule, the token permissions, the settings and their defaults come from where they live today). Their own safety checks stay in force.
- `new_project.py` keeps its rule that it never runs a git command that writes. `factory-setup` runs the git steps, only after the person agrees.
- Plain words in every prompt; one screen per step by default, detail behind `--verbose`.
- GitHub Free: no branch protection or environment secrets are assumed.

## Docs

- README "Start here" becomes: clone the starter, run `./factory-setup`. The manual steps stay in the guides as "what the script does".
- `new_project.py`'s printed "Next:" block, `code-skeleton.md` "Start a real project" and "Left to do by hand": today they tell people to start a new history with `git checkout --orphan` and treat a kept history as the exception. All three change: the history is kept, and the script does the rest.
- `issues-and-board.md`: says how the board works on a personal account without a token (issue #407).
- One short guide, `docs/guides/setup.md`: the three paths, what is asked, the teammate note, and the "later" list.
- `installing.md`: `install.sh` sets up a machine; `factory-setup` sets up a project.
- `installing-into-a-repo.md`: the board files, templates and `make board` now come with the install.
- `next.md`: which setups `make next` runs (Claude Code on a Claude model or through the gateway).
- The deploy guides (`deploy/README.md`, `proxy`, `observe`, `watch`) and `ci-runner.md`: each starts with one line, "`./factory-setup --add <name>` does these steps", and keeps the steps for people who do them by hand.

## Left to the builder

- The language of the script (a Python entry in `factory/scripts/` with a thin `./factory-setup` wrapper fits how `make new-project` works today).
- How "already done" is read for a second run (the real state is preferred over a state file).
- Whether GitHub's token page can be pre-filled through its link.
- How to check a Claude Code sign-in and folder trust without spending tokens.
- The exact wording of prompts, within the rules above.
- Test approach (a fake `gh`, temporary repositories, the starter's existing test style), including the first-push and first-CI case of a kept history.
- Splitting the work into tasks. Suggested order, each merged on its own: the machine checks and path 1; the AI section; the `make next` gateway change; the installer extension (board files); path 2; path 3; `--join`; path 4 (production, the largest; its ssh steps tested against a throwaway host or container); the extras.
- How the production steps run on the host (one small script sent over ssh per step, or commands one by one), as long as no secret crosses the command line or the screen.
