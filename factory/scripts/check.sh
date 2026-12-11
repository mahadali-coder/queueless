#!/bin/sh
# The gate. See docs/guides/the-gate.md. Exit 0 is pass, exit 2 is fail.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# The same folders the Makefile adds: uv, the downloaded tools, pnpm and node.
PNPM_HOME="${PNPM_HOME:-$HOME/.local/share/pnpm}"
PATH="$HOME/.local/bin:$PNPM_HOME:$PNPM_HOME/bin:$PATH"
export PNPM_HOME PATH
exec uv run --frozen --project "$here/.." python "$here/check.py" "$@"
