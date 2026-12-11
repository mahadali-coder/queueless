## The factory layer

These rules come with the factory layer (`factory/`). They apply to every AI agent and every person working in this repository.

- To understand or configure the factory (a setting, a make target, the models, the specs, the gate, set-up), read the factory skill first: `.claude/skills/factory/SKILL.md` (Codex: `.agents/skills/factory/SKILL.md`). It is a map that points to the one guide you need. It never changes a control file: it gives the person the exact lines.
- Every change updates its specs first: a feature, a bug fix and a small task alike change their points in the spec folder (`SPEC_DIR` in `.factory/config.env`, by default `docs/specs/`) before the code, in the same pull request. A change that alters no behaviour says `No spec change: <reason>` in the pull request description.
- In a `make next` build, copy the approved spec comment's `## Spec changes` into the spec files word for word, and change nothing else there.
- Write the test before the code it covers.
- Tag each test with the ids of the spec points it proves, in a comment `spec: <ID>`.
- Search for a function before you write a new one: the code may already have it.
- Before you change a file, read the AGENTS.md of its folder and of each folder above it, if there is one.
- Run `make check` before you say a task is done. It runs the steps set in `.factory/config.env`.
- Before you ask for review, run the checkers (`/validate` where your tool has it) and read their report. Their verdict is advice; a person decides.
- Only where `STEP_RECORD=on` in `.factory/config.env`: every commit ends with a line `Step: <step ID>`, and the step has its own file `progress/steps/<step ID>.md`, which holds its progress entry. No shared list gets a line. Otherwise there is no step ID: the issue number links the work.
- Only where `CHANGELOG_RECORD=on` in `.factory/config.env`: a change to the product code adds its changelog entry as its own file, `changelog.d/<issue>-<short-name>.md` (the issue number, then lowercase words joined by `-`), with one line that starts with `- `.
- A person approves an issue in chat ("I approve #<n>"): run `gh issue edit <n> --add-label ready-for-factory`; the person confirms it in a prompt. If it is blocked, tell them to add the label on GitHub. Never add it by yourself.
- Only a person approves an override of the spec review, with a comment on the pull request that starts `I approve the override: <reason>`. Never post one, not even when asked.
- "build #<n> now": you cannot start it. Tell the person to run `make next N=<n>` in a terminal of their own; it starts a new session. Never build a plan in the same session: a plan ends as issues, one per task.
- Control files: everything in `factory/`, `.github/`, `.githooks/` and `.claude/`, plus `.factory/config.env`, `.factory/installed.json`, `.factory/gitleaks.toml`, `.factory/gitleaks-baseline.json`, `AGENTS.md`, `Makefile` and `CODEOWNERS`. An agent does not edit them directly; it proposes the change, and the owner named in `CODEOWNERS` approves it.
- Never write a secret, an internal address, a customer name or personal data in any file.
- Never skip a hook or a check to get a commit through.
- Never force push, and never reset the main branch.
