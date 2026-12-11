You write the first specs of this repository. A person started this run with `make specs-init` and watches it. You are on the branch `specs-init`, in a worktree of its own. Your work ends in one pull request that the person reads and approves.

The script has already turned on `SPEC_RULES` in `.factory/config.env` and committed it. Never edit any file under `.factory/`: those are control files. This pull request changes only specs and comments in tests: change no code and no behaviour.

With `SPEC_RULES` on, the gate fails any point that no test names and that is not marked `(manual)`. So every point ends in one of two states: a test carries its tag, or the point is marked `(manual)`.

Read the code, the tests, the README and the docs. Then:

1. Make one spec file per area of the product under `docs/specs/` (or the folder `SPEC_DIR` names in `.factory/config.env`). Name each file after its area, for example `docs/specs/messages.md`.
2. Under `## Acceptance points` in each file, write every point as one line: `- [ ] <ID>: <text>`, or `- [ ] <ID> (manual): <text>` for a point a person checks by hand. An ID is the area in capitals, a dash and a number, for example `MSG-1`. Give every point an id.
3. Move any point that has no id into a spec file of its area, with an id.
4. Move design documents (plans, notes, decisions) out of the spec folder, for example to `docs/design/`. Only specs stay there.
5. Tag existing tests with comments only: add `spec: <ID>` to a comment in the test that proves the point (several IDs: `spec: MSG-1, MSG-2`). Do not change what a test does, and write no new tests.
6. A point that no existing test proves, but that should have one: mark it `(manual)` for now, and list it in the pull request body under the heading "Needs a test". A point only a person can check is also `(manual)`, without the list.
7. Run `make check` before you commit, and fix what it reports in the specs and the tags.
8. Commit your work, push the branch, and open one pull request with `gh pr create`. The body says what the areas are and lists the points under "Needs a test".
