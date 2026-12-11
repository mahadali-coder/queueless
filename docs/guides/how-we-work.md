# How we work

| Step | Who | Result |
|---|---|---|
| 1. Spec | A person, with an agent's help | The change to the spec files in `docs/specs/`: what the product will do, and how we know it is done |
| 2. Plan | An agent; a person approves | A list of small tasks, each with its test |
| 3. Build | Agents | The approved spec text in the spec files, a test written first for each task and tagged with its point's id, the code, and the docs the change made untrue |
| 4. Check | Scripts, then AI checkers | Automatic checks pass, the spec review in CI passes where it is on, and a person reads the checker report |
| 5. Review and merge | A person | The change is on the main branch |

Rules:

- No code before an approved spec.
- The specs say what the product does today. Every change updates its specs first: a feature, a bug fix and a small task alike. A change that alters no behaviour says `No spec change: <reason>` in the pull request description.
- Every change updates the docs it makes untrue (the files `DOCS_PATHS` names), in the same pull request, after the code.
- One task, one commit or a few. Where `STEP_RECORD=on` (the starter), each commit names its step; a project names the issue instead.
- If a check fails, fix the cause. Do not weaken the check.

How the work goes from an idea to a merge, with the agent: [how-work-flows.md](how-work-flows.md).

To take the next approved task from the issues, run `make next`. See [next.md](next.md). On that path every issue gets a spec step first: the agent posts the spec change as a comment on the issue, a person approves it, and the build copies it into the spec files word for word. The approved spec comment is the spec and the plan: there is no separate plan step.

Specs live in `docs/specs/` (the setting `SPEC_DIR`). See [specs/README.md](../specs/README.md) for the form of an acceptance point and the test tag `spec: <ID>`. The gate's spec steps are in [the-gate.md](the-gate.md), "The spec steps"; the spec review in CI and the override are in [checkers.md](checkers.md), "The spec review in CI".

For the steps of a first change (issue, approve, `make next N=<n>` or `make start`, test first, `make check`, the pull request; the `Step:` line, the step file and the changelog entry only where `STEP_RECORD` and `CHANGELOG_RECORD` are `on`), see "Your first change" in the [top README](../../README.md#your-first-change).
