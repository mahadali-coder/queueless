#!/bin/sh
# Sets up this machine to work in this repository, with one command. See README.md.
# Usage: ./install.sh [--setup <key>] [--no-sudo] [--yes] [--smoke-test] [--check]
#        ./install.sh --uninstall [--tools] [--yes]
# This file needs sh and curl. It gets uv, then hands every argument to
# factory/scripts/install_machine.py. Everything else is there, with tests.

case "$(uname -s)" in
  Linux)  system=linux ;;
  Darwin) system=macos ;;
  *)      echo "Unsupported system. Use Linux or macOS. On Windows, use WSL."; exit 1 ;;
esac

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1

# The same folders the Makefile adds: uv, the downloaded tools, pnpm and node.
# The path as it was is kept, so the installer knows when a new terminal would not find the
# tools in ~/.local/bin (#432). ./factory-setup hands over the person's own, from before it
# added that folder. (A value exported in the person's own shell would win too; nothing sets one.)
FACTORY_ORIGINAL_PATH="${FACTORY_ORIGINAL_PATH-$PATH}"
PNPM_HOME="$HOME/.local/share/pnpm"
PATH="$HOME/.local/bin:$PNPM_HOME:$PNPM_HOME/bin:$PATH"
export FACTORY_ORIGINAL_PATH PNPM_HOME PATH

if ! command -v uv >/dev/null 2>&1; then
  for word in "$@"; do
    if [ "$word" = "--uninstall" ]; then
      echo "uv is not on this machine, so the record of the installer cannot be read."
      echo "Nothing was removed."
      exit 1
    fi
  done
  if ! command -v curl >/dev/null 2>&1; then
    echo "curl is missing, and nothing can be installed without it. Install it:"
    if [ "$system" = "linux" ]; then
      echo "  sudo apt-get install -y curl ca-certificates"
    else
      echo "  xcode-select --install"
    fi
    echo "Then run ./install.sh again."
    exit 1
  fi
  # The pinned version of uv has one source: the UV_VERSION line of factory/factory.mk.
  uv_version=$(sed -n 's/^UV_VERSION := //p' "$here/factory/factory.mk")
  if [ -z "$uv_version" ]; then
    echo "factory/factory.mk has no UV_VERSION line, so the version of uv to install is not known."
    exit 2
  fi
  echo "install   uv"
  curl -LsSf "https://astral.sh/uv/$uv_version/install.sh" | sh
  if ! command -v uv >/dev/null 2>&1; then
    echo "FAILED    uv: the download did not install it. Check the network, then run"
    echo "./install.sh again."
    exit 1
  fi
  FACTORY_INSTALLED_UV=1
  export FACTORY_INSTALLED_UV
fi

# The person's own values of what `uv run` changes (or that there was none) are kept aside: the
# installer puts them back before it starts anything, so make check and the rest see the
# person's environment, not the installer's (#422; factory/scripts/child_env.py). PATH is kept
# with the folders above: the tools the installer gets are there.
for name in PYTHONPATH PATH VIRTUAL_ENV UV UV_RUN_RECURSION_DEPTH LC_CTYPE; do
  if eval "[ \"\${$name+set}\" = set ]"; then
    eval "FACTORY_PERSON_$name=\"set:\$$name\""
  else
    eval "FACTORY_PERSON_$name=unset"
  fi
  export "FACTORY_PERSON_$name"
done

cd "$here" || exit 1
# Without this, Python holds its lines back when the output is a pipe (`| tee`, CI): a line
# would then come after the output of the command it announces.
export PYTHONUNBUFFERED=1
exec uv run --frozen --project factory python factory/scripts/install_machine.py "$@"
