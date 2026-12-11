#!/bin/sh
# Blocks a few dangerous actions. Input: one JSON object on standard input.
# Exit 2 with a reason blocks; exit 0 allows; exit 3 with `ask: <question>` on standard output
# asks the person (#334: the approval labels). See docs/guides/the-gate.md.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PATH="$HOME/.local/bin:$PATH"
export PATH
exec uv run --frozen --project "$here/.." python "$here/guard.py"
