#!/bin/sh
# The hook script for OpenCode: hook.sh pre. The plugin gives the JSON on standard input.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PATH="$HOME/.local/bin:$PATH"
PYTHONPATH="$here/../../scripts${PYTHONPATH:+:$PYTHONPATH}"
export PATH PYTHONPATH
exec uv run --frozen --project "$here/../.." python "$here/oc_hook.py" "$@"
