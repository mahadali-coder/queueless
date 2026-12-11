# .githooks

Git hooks of this project. `make setup` tells git to use this folder.

Hooks give fast feedback. A person or an agent can skip them, so they are not the gate. The gate is the required check in CI.

| Hook | Runs |
|---|---|
| `pre-commit` | `factory/scripts/check.sh --commit`: lint, type check, secret scan of what is staged |
| `pre-push` | `factory/scripts/check.sh --full`: every check |

See `docs/guides/the-gate.md`.
