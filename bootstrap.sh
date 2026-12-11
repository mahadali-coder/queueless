#!/bin/sh
# Checks the base tools that everything else needs. Needs no other tool.
# Usage: ./bootstrap.sh

case "$(uname -s)" in
  Linux)  system=linux ;;
  Darwin) system=macos ;;
  *)      echo "Unsupported system. Use Linux or macOS. On Windows, use WSL."; exit 1 ;;
esac

hint() {
  if [ "$system" = "linux" ]; then
    echo "sudo apt-get install -y $1"
  else
    echo "xcode-select --install"
  fi
}

missing=0
for tool in git make bash curl; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf 'ok       %s\n' "$tool"
  else
    printf 'MISSING  %s   install with: %s\n' "$tool" "$(hint "$tool")"
    missing=1
  fi
done

if [ "$missing" -ne 0 ]; then
  echo "Install the missing tools, then run ./bootstrap.sh again."
  exit 1
fi
echo "Base tools found. Next: make setup"
