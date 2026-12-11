# Specs

The specs say what the product does today. One file per feature or area. A spec is never frozen: when the product changes, its spec changes first, in the same pull request as the code.

A spec has this section:

    ## Acceptance points

    - [ ] LOGIN-1: A user can log in with an email address and a password.
    - [ ] LOGIN-2: A wrong password is refused, and the answer does not say whether the email exists.
    - [ ] LOGIN-3 (manual): The login page reads well on a phone.

Rules for acceptance points:

- Each point can be checked with yes or no.
- Each point is one line: `- [ ] <ID>: <text>`, or `- [ ] <ID> (manual): <text>` for a point a person checks by hand.
- The id is the area in capitals, a dash and a number, for example `LOGIN-2`. It is unique in this folder. Changing a point's text keeps its id. A new behaviour gets a new id, and the id of a removed point is never used again.
- The points are under the heading `## Acceptance points`, exactly as written here. The gate and the spec checker look for that heading.

**Tests name the points.** A test names the ids it proves in a comment: `# spec: LOGIN-2`, or several, `# spec: LOGIN-1, LOGIN-2`. It counts only in a test file (for example `test_*.py`, `*.test.ts`, or a file under a `tests/` folder), and never under `factory/`. A point marked `(manual)` needs no test; the AI spec checker still reads it against each change.

**Every change updates its specs first.** A feature, a bug fix and a small `make next` task each change the spec before the code. With `make next`, the spec step posts the change of every spec file it touches as one comment on the issue. A person approves it, and the build copies that text into these files word for word. A change that alters no behaviour says `No spec change: <reason>` in the pull request description. See [how-we-work.md](../guides/how-we-work.md) and [next.md](../guides/next.md).

**The setting `SPEC_RULES`.** With `SPEC_RULES=on` in `.factory/config.env`, the full gate fails a point with no id, a point with no test that names it, a test that names an unknown id, and an id used twice. With it off, these checks do not run. An existing project turns it on with `make specs-init`. See [the-gate.md](../guides/the-gate.md).

This README is not a spec: the gate does not read its points.

The folder is the setting `SPEC_DIR` in `.factory/config.env`.
