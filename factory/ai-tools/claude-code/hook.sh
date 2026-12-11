#!/bin/sh
# The one hook script for Claude Code: hook.sh pre | post | stop | start | prompt | end.
# The hook's JSON comes on standard input. See docs/guides/ai-tool-setup.md.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PATH="$HOME/.local/bin:$PATH"
PYTHONPATH="$here/../../scripts${PYTHONPATH:+:$PYTHONPATH}"
export PATH PYTHONPATH
# #278 fix round 1: run uv only from a full path, and only when no one else can change it
# (the file not writable by group or others, its folder not by others). Exit 3 is not exit 2,
# but the pre command in .claude/settings.json turns any other exit into a block.
uv=$(command -v uv) || { echo "hook: uv is not on PATH, so the guard cannot run." >&2; exit 3; }
case $uv in
    /*) ;;
    *) echo "hook: uv is not a program file ($uv), so the guard cannot run." >&2; exit 3 ;;
esac
file_mode=$(ls -lLd -- "$uv" | cut -c6,9)
folder_mode=$(ls -lLd -- "$(dirname -- "$uv")" | cut -c9)
case "$file_mode$folder_mode" in
    *w*) echo "hook: $uv or its folder can be changed by others, so the guard does not run it." >&2
         exit 3 ;;
esac
# Fix round 2: the real file must be a program file (ELF or Mach-O), not a script, and must not
# lie inside the project, where an agent may write.
# Every link is followed by hand: `readlink -f` is not on every macOS (#386).
real=$uv
links=0
while [ -L "$real" ]; do
    links=$((links + 1))
    link=$(readlink -- "$real") && [ "$links" -le 40 ] ||
        { echo "hook: cannot read where $uv leads." >&2; exit 3; }
    case $link in
        /*) real=$link ;;
        *) real=$(dirname -- "$real")/$link ;;
    esac
done
# The folder on a line of its own: joined with `/$(basename ...)`, the status would be basename's.
real_folder=$(CDPATH= cd -P -- "$(dirname -- "$real")" 2>/dev/null && pwd -P) ||
    { echo "hook: cannot read where $uv leads." >&2; exit 3; }
real=$real_folder/$(basename -- "$real")
project=$(CDPATH= cd -- "$here/../../.." && pwd -P)
case $real in
    "$project"/*) echo "hook: $real is inside the project, so the guard does not run it." >&2
                  exit 3 ;;
esac
magic=$(head -c 4 -- "$real" | od -An -tx1 | tr -d ' \n')
case $magic in
    7f454c46|cffaedfe|cefaedfe|cafebabe) ;;
    *) echo "hook: $real is not a program file, so the guard does not run it." >&2; exit 3 ;;
esac
# Fix round 3: uv takes a project into a workspace declared in a pyproject.toml above it, with
# that workspace's lock and .venv, so the hook refuses one at the top of the project or above.
folder=$project
while :; do
    if [ -f "$folder/pyproject.toml" ] && grep -q workspace "$folder/pyproject.toml"; then
        echo "hook: $folder/pyproject.toml names a uv workspace, so the guard does not run." >&2
        exit 3
    fi
    [ "$folder" = / ] && break
    folder=$(dirname -- "$folder")
done
# The factory's venv is always factory/.venv; no settings file is read; the real file runs.
unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV
exec "$real" --no-config run --frozen --project "$here/../.." python "$here/cc_hook.py" "$@"
