#!/bin/sh
# The tool-neutral part of /validate. See docs/guides/checkers.md.
# prepare | collect <checker> | report. The result is advice; report always exits 0.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PNPM_HOME="${PNPM_HOME:-$HOME/.local/share/pnpm}"
PATH="$HOME/.local/bin:$PNPM_HOME:$PNPM_HOME/bin:$PATH"
export PNPM_HOME PATH
exec uv run --frozen --project "$here/.." python "$here/validate.py" "$@"
