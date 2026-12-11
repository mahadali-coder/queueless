# A day with `make next`

Back to the map: [SKILL.md](SKILL.md). The full story: `docs/guides/next.md`. The whole path from an idea to a merge: `docs/guides/how-work-flows.md`.

`make next` is a person's command: it starts an AI session, so it refuses inside one. When the person asks to build, give them the command; do not run it.

```
make next             the oldest ready issue: show it, ask y/n, start
make next N=<n>       issue n (every rule still applies)
make next WHY=yes     every ready-for-factory issue, and what holds it back
make next FREE=<n>    give issue n back
```

## The three steps of one issue

1. **The spec step.** Only an approver (a login in `QUEUE_APPROVERS`) gets it. `make next` claims the issue and starts a session. The AI reads the issue, the specs and the code, and posts the spec as one issue comment that ends with `## Spec changes`. Nothing is built and nothing is pushed.
2. **"Approve the spec on #n and build now? [y/n, Enter = n]".** After the spec step, `make next` prints the spec's link and asks. Enter is no: read the spec first. On y it adds `spec-approved` with your sign-in and starts the build in the same run. On n, approve later: add `spec-approved` on GitHub, then run `make next` again. To change the spec in the spec session, ask the AI: it posts the new spec as a new comment, and `make next` asks about the newest one. A spec comment edited after it was posted gets no question: "the spec on #n was edited after it was posted: read it, then add spec-approved on GitHub". Approving is yours: the AI never adds `spec-approved`, so it cannot approve inside the session.
3. **The build.** A new branch `<n>-<short name>` in a worktree next to your checkout (`../<folder>-<n>`). The AI copies the spec changes into `docs/specs/` word for word, writes the test first, then the code, runs `make check` and `/validate`, commits, and writes the pull request body to `.factory/next/pr-<n>.md`.

## The AI never pushes

When the build session ends, `make next` shows the branch, the commits (one line each) and the whole pull request body. Then it asks:

```
Push <branch> and open the pull request on <repo>? [y/n, Enter = y]
```

On y it runs `git push` (the pre-push check runs) and `gh pr create`, and prints the link. On n the branch stays on this machine; the next `make next` asks again before it offers anything new. A person reviews the pull request and merges it.

## Review comments

When a maintainer comments on the pull request, the next `make next` asks first:

```
PR #<n> has review comments. Continue that session to fix them? [y/n, Enter = y]
```

On y it opens the build's own session again (Claude Code and Codex keep it; other tools start a new one with the same files) with the comments in `.factory/next/review-<n>.md`. The AI fixes them within the approved spec, runs `make check`, commits, and writes its answer to `.factory/next/reply-<n>.md`. When the session ends, `make next` asks to push, then shows the reply whole and asks "Post this reply on PR #<n>?". Nothing is posted before you say y.

## How many runs one issue takes

| Run | What happens |
|---|---|
| 1 | Spec step, y to "Approve ... and build now?", build, y to the push: the pull request is open |
| 2 | Only if a maintainer left review comments: fix them, push, post the reply. One run per round of comments |

One more run each time you answer n (to the approval or the push), or when the session ended before the work was done: `make next` finds the kept worktree and carries on from there.

Example, issue #12, an approver working alone:

```
make next          offers #12 -> y -> spec posted -> approve and build now? y
                   -> build -> push and open the pull request? y -> PR #13
(the reviewer asks for a change on PR #13)
make next          PR #13 has review comments -> y -> fix -> push? y -> post this reply? y
(the reviewer merges PR #13; #12 closes)
```

A person who is not an approver starts at the build: an approver runs the spec step and adds `spec-approved` first.

## Where things are during the day

- Your main checkout stays on `main`, clean. The work is in `../<folder>-<n>`.
- `make next WHY=yes` lists every ready issue and the rule that holds each one back.
- Something stopped: [troubleshooting.md](troubleshooting.md), "`make next` stopped".
- Give an issue back with `make next FREE=<n>`. It refuses while commits are not pushed: push them first (run `make next` again), or remove them by hand.
