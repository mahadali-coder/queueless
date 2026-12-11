# When something goes wrong

Back to the map: [SKILL.md](SKILL.md). The full list of errors: `docs/guides/troubleshooting.md`. Start with `make doctor` when a tool seems missing.

Explain first, then fix. Tell the person what the message means in plain words, the one command or step, and who does it: **you** (the person and their AI tool) or **a person** (an approver or the owner in `CODEOWNERS`, because it is a control file, a label or GitHub). Never skip a hook, weaken a check or edit a control file to get past a failure. After three failed attempts at one problem, stop and hand over to a person.

## `make check` failed

`make check` prints one line per step: `pass`, `fail` or `not run`, with the reason after `== <step> failed ==`. When lines were cut, the last line says how to see them: run the step's `$` command. While you fix, `make check-changed` is faster; run `make check` once more before you hand over. `not run` is not a failure: the line says why (for example `SPEC_RULES` off, or `STEP_RECORD` off in a project).

| Step | What it means | What to do | Who |
|---|---|---|---|
| `secret_scan` | The scanner found what looks like a key or password, in a file or in any commit since main. It names the file, line and rule, never the secret | Take the value out of the file and out of the commit: not pushed yet, `git commit --amend`; already pushed, tell a person (the key must be replaced anyway). Keep secrets in `.env`, which git ignores. A real key that was committed: tell a person, who replaces it | you; a real key or a false finding: a person (`factory/gitleaks.toml` is a control file) |
| `progress` | Only where `STEP_RECORD=on` (the starter): a commit has no `Step:` line, or the step has no file in `progress/steps/` | Amend the commit message, or add the step file. See `docs/guides/recording-progress.md` | you |
| `issue_link` | The branch or the pull request names no open issue. On your machine it only warns | Name the branch `<issue number>-<short name>`, or write `Closes #<n>` in the pull request | you |
| `spec_ids` | A spec point has no id, an id is used twice, a point has no test, or a test names an id no spec has | Add `spec: <ID>` to the test that checks the point, or mark the point `(manual)`. See [specs.md](specs.md) | you |
| `spec_match` | In a `make next` build: the spec files differ from the approved spec comment | Copy the comment's `## Spec changes` into the spec files word for word. To change the spec itself, an approver runs the spec step again | you; a new spec: a person |
| `spec_change` | Only a warning here: product code changed and no spec did | Change the spec, or put `No spec change: <reason>` in the pull request description | you |
| `lock_agrees` | A `pyproject.toml` and its `uv.lock` do not agree | The line names the folder: run `uv lock` there and commit both files | you; under `factory/`: a person |
| `lock_workspace` | A `uv.lock` is not the one uv installs from, or `.gitignore` hides it | Do what the line says (move or delete the extra lock, or take it out of `.gitignore`). See `docs/guides/the-gate.md` | you |
| `dep_audit` | The package audit found a security advisory in a package you use. The database is live, so this can start on a day you changed nothing | Update the package to a fixed version and commit the lock file (new versions must be seven days old). No fixed version yet: a person accepts the advisory with a reason and an `ignoreUntil` date in `factory/osv-scanner.toml`, by pull request | you; a package in `factory/uv.lock`, or accepting: a person |
| `lint` | The linter found a problem in the code style or a likely bug | Fix the line it names; run the step's `$` command to see all | you |
| `typecheck` | The type checker found a type error | Fix the type at the line it names | you |
| `test` | A test failed. The failing test is in the last lines | Read the assertion, fix the code (or the test, if the spec changed), run `make check-changed` | you |
| `factory_tests` | The factory's own tests: they run when a control file changed | Your change should not touch control files. If it does not and they fail, tell a person | a person |

## A push was refused

A push runs the pre-push hook: a fast check (secret scan, progress, issue link, lint, type check, the tests the change affects). Git then prints that the push failed, after the gate's lines. Fix the failed step as above and push again. Never use `--no-verify`.

| Line | What it means |
|---|---|
| `pre-push: fast stage (PRE_PUSH_STAGE=fast)` | The fast check ran; CI runs the full one on the pull request. Run `make check` to run it here |
| `the gate did not pass, so nothing was pushed.` | Set-up's first push stopped: run `make check` to see what failed, fix it, run `./factory-setup` again |

## The guard blocked a command

In an AI session, the guard (`factory/scripts/guard.py`) reads each command before it runs. A block starts with `guard:` and gives the reason. It protects the rules: the AI never edits control files, never pushes and never reads secrets. Do not try another way round it; explain the reason and give the person the step.

| Reason (part) | Why, and what to do |
|---|---|
| `is a control file. Write the change as a patch in the pull request;` | Control files change only by a person. Write the exact lines and hand them over ([SKILL.md](SKILL.md)) |
| `In a make next build, make next pushes and opens the pull request after you` | The AI never pushes. Commit, write the pull request body, end the session: `make next` asks the person |
| `this push skips the hooks.` | `--no-verify` is never allowed. Fix the failure instead |
| `is not allowed (a force push or a mirror)` | No force push. Make a new commit |
| `this push names a refspec, another remote or a path` | The AI does not push. In a `make next` build: run `make next` again and answer y. Otherwise a person pushes the current branch only: `git push -u origin <branch>` |
| `git reset --hard on main is not allowed.` | Work on a branch, never rewrite main |
| `this shows the GitHub token` | The AI never reads secrets; `gh` and `git` use the token themselves |
| `This adds an approval label` | Only a person sets `ready-for-factory` or `spec-approved`: on GitHub, or in a prompt they confirm |
| `is outside the repository. An agent deletes only inside it.` | The AI changes files only in this repository |
| `make next starts a build session: run it in a terminal of your own` | `make next` refuses inside an AI session. Give the person the command |

More reasons: `docs/guides/ai-tool-setup.md`, "What the hooks do not stop".

## `make next` stopped

| Line | What it means | What to do |
|---|---|---|
| `no open issue is labelled ready-for-factory` | Nothing is approved | A person adds `ready-for-factory` to an issue ([first-day.md](first-day.md)) |
| `no more ready issues (make next WHY=yes says why the others wait)` | Issues wait for a rule | `make next WHY=yes` prints the rule for each |
| `is not offered:` | That issue fails a rule, named after it | Fix what the rule says, or ask a person (`docs/guides/next.md`, "What it offers, and why not") |
| `needs a spec: an approver must run the spec step` | Only an approver may run the spec step | Ask an approver to run `make next` |
| `gh is not signed in: run gh auth login -s workflow,project` | GitHub sign-in is missing | Run that command |
| `is not on PATH: install` | Your AI tool is not installed here | Install it as the line says (`./install.sh`), then open a new terminal |
| `the working tree has changes: commit them or put them away first` | `make next` needs a clean main checkout | `git stash -u`, or commit on a branch |
| `not main: run make next from` | You are on a branch | `git switch main` |
| `no approvers: add your login to QUEUE_APPROVERS (.factory/config.env)` | Nobody may approve | A person adds the login, by pull request |
| `exists already and holds` | A worktree from an earlier run has work in it | Carry on there, or remove it with the two commands it prints |
| `FREE kept local work on` | A local branch `<n>-…` is left over | Finish it (`make next` asks to push it), or delete the branch |
| `commits not pushed: push them (run` | `make next FREE=<n>` refuses: work is only on this machine | Run `make next` again and answer y to push, or remove the commits by hand |
| `has work on it: open its pull request, or delete it` | The branch on GitHub has work | Open its pull request, or delete the branch if the work is not wanted |
| `stays local: nothing pushed` | You answered n to the push question | Run `make next` again: it asks again |
| `no pull request yet: carry on with` | The session ended with no commit | Carry on in the worktree it names, or `make next FREE=<n>` |
| `the push failed (the lines above say why): no pull request opened` | The pre-push check failed | Fix it in the worktree, then `make next` again |
| `your Codex default` or `is not a model name` | The Codex model or reasoning level of this machine (`CODEX_MODEL`, `CODEX_EFFORT`) | Codex model or reasoning: run `./factory-setup --ai` |

## `make doctor` and set-up

| Line | What to do |
|---|---|
| `problem(s). Follow the STATUS column, then run make doctor again.` | Do what the STATUS column says for each tool |
| `.new file(s) from factory/install are still here.` | A person merges each into its file, or deletes it |
| `(advice only).` | A warning only; read it, nothing is broken |
| `Run it yourself:` after `superpowers for <tool>: not installed`, or a `superpowers (<tool>)` row that says `missing` | A warning only: set-up installs the plugin best effort. The **person** runs the command the line gives, in their own terminal, then restarts the AI tool. The agent never installs plugins |
| `Warning: the package audit found` | Set-up pushed anyway and opened an issue `Package audit: …`. Every `make check` fails on `dep_audit` until the package is updated or a person accepts the advisory. Then close the issue |
