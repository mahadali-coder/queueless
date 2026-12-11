#!/bin/sh
# The one hook script for Qwen Code: hook.sh pre | post | stop | start.
# The hook's JSON comes on standard input. See docs/guides/ai-tool-setup.md.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PATH="$HOME/.local/bin:$PATH"
PYTHONPATH="$here/../../scripts${PYTHONPATH:+:$PYTHONPATH}"
export PATH PYTHONPATH
exec uv run --frozen --project "$here/../.." python "$here/qc_hook.py" "$@"
