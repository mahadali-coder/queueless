#!/bin/sh
# Starts a command, such as an AI tool, with the agent's own GitHub login (issue #340).
# Usage: factory/scripts/as_agent.sh codex   (or opencode, qwen, ...)
# It reads the token from ~/.config/factory/agent-token into GH_TOKEN for `gh`, and points git's
# https password at gh, for that command only. It never prints the token. Claude Code needs
# none of this: its start hook does it. See docs/guides/agent-identity.md.
if [ "$#" -eq 0 ]; then
    echo "usage: factory/scripts/as_agent.sh <command> [arguments]" >&2
    exit 2
fi
folder="$HOME/.config/factory"
token_file="$folder/agent-token"
if [ -L "$folder" ] || [ ! -f "$token_file" ] || [ -L "$token_file" ]; then
    echo "as_agent: this machine has no usable agent token." \
         "Run ./factory-setup --add agent-identity." >&2
    exit 2
fi
# The file and its folder must be the user's own and closed to others (ls -l: rw------- and
# rwx------), as factory-setup writes them.
if [ ! -O "$folder" ] || [ ! -O "$token_file" ]; then
    echo "as_agent: ~/.config/factory or its agent-token belongs to another user." >&2
    exit 2
fi
case "$(ls -ld -- "$folder" | cut -c5-10)$(ls -l -- "$token_file" | cut -c5-10)" in
    ------------) ;;
    *) echo "as_agent: ~/.config/factory or its agent-token can be read by others." \
            "Run: chmod 700 ~/.config/factory && chmod 600 ~/.config/factory/agent-token" >&2
       exit 2 ;;
esac
GH_TOKEN=$(cat -- "$token_file") && [ -n "$GH_TOKEN" ] || {
    echo "as_agent: the agent token could not be read. Run make doctor." >&2
    exit 2
}
export GH_TOKEN
unset GITHUB_TOKEN GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN
GIT_CONFIG_COUNT=2
GIT_CONFIG_KEY_0=credential.https://github.com.helper
GIT_CONFIG_VALUE_0=
GIT_CONFIG_KEY_1=credential.https://github.com.helper
GIT_CONFIG_VALUE_1='!gh auth git-credential'
export GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0 GIT_CONFIG_KEY_1 GIT_CONFIG_VALUE_1
exec "$@"
