# The first day

Back to the map: [SKILL.md](SKILL.md). The full story: `docs/guides/setup.md` (set-up), `docs/guides/how-work-flows.md` (from an idea to a merge) and `docs/guides/tasks.md` (issues and labels).

## Right after set-up

1. Read the end of `./factory-setup`'s output: the summary lists what is not set yet and how to set it. If it starts with "Set up, but CI is red", see [troubleshooting.md](troubleshooting.md), the set-up advisory.
2. Run `make doctor`. Every tool should say `OK`; otherwise follow its STATUS column.
3. Sign in to GitHub and to your AI tool, once per machine:

| Tool | Sign in |
|---|---|
| GitHub (`gh`) | `gh auth login -s workflow,project` |
| Claude Code | `claude`, then `/login` |
| Codex | `codex login` |
| Qwen Code | `qwen`, then `/auth` |
| OpenCode | `opencode auth login` |

A teammate joining a project does not run `./factory-setup`: they clone the project (`gh repo clone <owner>/<name>`), run `./install.sh`, sign in to their AI tool, then run `make next`.

## Make or take an issue

Every piece of work starts from a GitHub issue, set-up work too.

- **Make one.** Tell your AI tool the idea, then say "make it an issue". The AI writes it with the headings of the "Task" template (`.github/ISSUE_TEMPLATE/task.md`): what to build, acceptance points that are yes or no, starting points, how we know it is done (one command), the spec. It suggests a kind label (`routine` or `judgment`) and a risk label, with a reason each. You can also open it on GitHub: New issue, "Task".
- **Approve it.** Only a person in `QUEUE_APPROVERS` approves, with the label `ready-for-factory`: say "I approve #<n>" and confirm the prompt, or add the label on GitHub. The AI never adds it by itself; with no prompt (Codex, or prompts off) the AI is blocked: add the label on GitHub. Not an approver? Ask one.
- **Take it.** In your own terminal, on `main`: `make next` (the oldest ready issue) or `make next N=<n>`. What happens then: [next-day.md](next-day.md).
- **By hand, with no spec step:** `make start ISSUE=<n> NAME=<short-name>` makes and pushes the branch; then open your AI tool in that folder.

## Where am I?

| Question | Ask |
|---|---|
| Which branch, what changed | `git status` |
| Which issues are ready, and why the others wait | `make next WHY=yes` |
| What is open: issues, pull requests, CI | say "status" to the AI (`gh issue list`, `gh pr list`, `gh run list`) |
| Where each issue is | the project board on GitHub: `Backlog`, `Ready`, `In progress`, `Review`, `Done`. CI moves the cards |
| Does this machine still work | `make doctor` |
| Does my change pass | `make check` |

## "Explain what just happened"

Ask the AI at any point: "explain what just happened", "why did this fail", "what do I do next". It answers in plain words, names the guide that says more, and gives you the one command to run. When it fails, see [troubleshooting.md](troubleshooting.md).

## The rules to know on day one

- `main` changes only by a pull request that a person merges; CI runs the gate on it.
- The AI never pushes, never sets `ready-for-factory` or `spec-approved` unless you confirm its prompt, and never edits control files (`.factory/config.env`, `AGENTS.md`, `Makefile`, `CODEOWNERS`, `factory/`, `.github/`, `.githooks/`, `.claude/`). It writes the lines and a person changes the file by pull request.
- Never skip a hook (`--no-verify`) or weaken a check. Fix the cause, or ask a person.

## Why it works this way

When a person asks "why", explain with these reasons:

- **An issue first.** Every change has a record of what was asked and who decided it. A person picks the work, not the AI.
- **A spec before code.** The person and the AI agree on *what* to build before *how*. The AI builds what was agreed, and each test names the spec point it checks.
- **A person approves.** `ready-for-factory` and `spec-approved` are decisions, so the AI cannot add them by itself.
- **The AI never pushes.** You see the commits and the pull request text before anything leaves your machine, and the checks run on every push.
- **The same checks for every change** (`make check`, then CI): AI or person, nothing reaches `main` without them. A failed check is fixed at its cause, never weakened.
- **The guard and the control files.** The AI cannot change the rules it works under (`AGENTS.md`, `factory/`, `.github/`, ...) or run risky commands; a person changes those by pull request.
- **A person merges.** The last decision stays with a person.

The full rules: `docs/guides/how-we-work.md`.
