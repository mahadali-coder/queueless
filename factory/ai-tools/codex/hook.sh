#!/bin/sh
# The hook script for Codex: hook.sh pre. The hook's JSON comes on standard input.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PATH="$HOME/.local/bin:$PATH"
PYTHONPATH="$here/../../scripts${PYTHONPATH:+:$PYTHONPATH}"
# Codex was not seen to give the project folder to a hook: it is where this script is.
FACTORY_PROJECT_DIR=$(CDPATH= cd -- "$here/../../.." && pwd)
export PATH PYTHONPATH FACTORY_PROJECT_DIR
exec uv run --frozen --project "$here/../.." python "$here/cx_hook.py" "$@"
