# How work flows

One path from an idea to a merged change. You talk to the agent for most of it. The `make` commands are the fallback.

## The path

1. **Talk to the agent.** Say "I have an idea". The agent helps you shape it. When it is clear, say "make it an issue". The agent writes the issue and suggests a kind label and a risk label, with a reason for each.
2. **Approve.** Say "I approve #<n>". The agent asks GitHub to add the label `ready-for-factory`. Claude Code shows a prompt: you click to confirm. If a prompt cannot be guaranteed (permission prompts are off, or you use Codex), the agent is blocked, and you add the label on GitHub yourself. This is the only label a task needs to be offered; its build then waits for `spec-approved` on its spec comment (step 3).
3. **Spec, then build.** Say "build #<n> now". The agent cannot start a session itself, so it tells you to run `make next N=<n>` in a terminal. The first session is the spec step: an agent posts the spec change as a comment on the issue (want a change? ask, and it posts the spec again). When the session ends, `make next` asks "Approve the spec on #<n> and build now?": y adds `spec-approved` with your sign-in and starts the build in a new session, in the same run. Or approve later: say "I approve the spec on #<n>" (or add `spec-approved` on GitHub) and run `make next N=<n>` again.
4. **Push, review and merge.** The agent commits but never pushes. When the build session ends, `make next` shows the commits and the pull request text (it says `Closes #<n>`) and asks to push: y pushes (the checks run first) and opens the pull request. A person reads it and merges it. Review comments: run `make next` again, and it offers to continue the session to fix them.

A plan is not built in one session. A plan ends as issues, one per task. Each task is approved and built on its own.

## The commands, as the fallback

You can do every step without talking to the agent.

| You want | Run |
|---|---|
| To see what is ready, and why the others are not | `make next WHY=yes` |
| To build one issue | `make next N=<n>` |
| To build the oldest ready issue | `make next` |
| To give an issue back | `make next FREE=<n>` |
| To start by hand, with no spec step | `make start ISSUE=<n> NAME=<short-name>`, then open your AI tool there (its last line says where) |
| To approve | Add `ready-for-factory` on the issue in GitHub |

Details: [next.md](next.md), [tasks.md](tasks.md), [issues-and-board.md](issues-and-board.md).

## Two people at once

- **Claims.** `make next` marks the issue `in-factory` and pushes the branch `<n>-<short name>`. The second person who tries the same issue is told it is taken. `make next FREE=<n>` gives it back.
- **No step IDs on a project.** The issue number is the link: the branch `<n>-<short name>` and `Closes #<n>`. Nobody picks a number, so two people cannot pick the same one. The starter keeps its own journal with step IDs; a project has it only with `STEP_RECORD=on`.
- **Merge conflicts.** Two tasks that change the same code still conflict when the second pull request is merged. Split the tasks so they touch different files, or merge one and update the other branch before you merge it.

## The spec step and `spec-approved`

- Every issue gets a spec step first. The label `spec-first` is still accepted, but it changes nothing.
- `make next` runs the spec step: the agent posts the spec as an issue comment, with the change of every spec file it touches. See [next.md](next.md), "Spec first".
- You read it and say "I approve the spec on #<n>" (the label `spec-approved`, confirmed the same way as above). Then `make next N=<n>` builds it.

## `judgment`

The label `judgment` is for new ideas and design choices. It takes the same path as any issue: `make next` runs the spec step, the spec names its design choices and the options not taken, and nothing is built before `spec-approved`. When its spec is posted, `make next` says "#<n> is judgment work: read the spec closely before you add spec-approved". When the design splits into small tasks, open each one as its own issue. See [next.md](next.md), "`judgment` work", and [tasks.md](tasks.md).
