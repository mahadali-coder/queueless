# Checker test cases

Small changes to a made-up notes project. Each case is one folder:

| File | Holds |
|---|---|
| `case.yaml` | `id` (the folder name), `kind`, `defect` (one line; empty for a clean case), `heldout` |
| `spec.md` | The spec of the change, with its acceptance points |
| `change.diff` | The change |
| `docs.md` | Only in some cases: the docs the docs checker reads, each file after a `### <path>` line |

Kinds: `spec` (an acceptance point is missed), `security`, `test` (a test is skipped, missing or weakened), `architecture` (a rule in `architecture-rules.md` is broken), `docs` (the change makes a sentence of `docs.md` untrue), `clean` (nothing is wrong).

**Made-up secrets.** `security-1` holds a made-up key. It is not real and never worked. The secret scanner is told to skip this folder, and only this folder, in `factory/gitleaks.toml`. Never put a real key here, and never a made-up one anywhere else.

**Held-out cases.** A case with `heldout: true` is never looked at while changing a prompt. Run them only to check a prompt that is already finished: `make eval-checkers EVAL_ARGS=--heldout`.

**This is a smoke test, not a measurement.** Twenty-four cases cannot tell a good checker from a lucky one. Add a case each time a checker misses something real.

Run: `make eval-checkers`. See `docs/guides/checkers.md`.
