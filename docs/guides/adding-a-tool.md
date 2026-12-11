# Adding a tool

A tool may not be used until it is in `factory/tools.yaml`. This keeps every machine the same.

1. Add an entry to `factory/tools.yaml`. Fill every field. Put the version in quotes.
2. Give an install command for Linux and for macOS that needs no administrator rights.
3. Give a `verify` command that prints the version.
   If the tool is one downloaded file, install it with `factory/scripts/fetch_tool.py` and give a `checksum` for Linux and for macOS. Take the checksums from the project's own release page. Do not pipe a download into a shell.
4. Say who needs the tool with `needed` (table below).
5. Run `make setup`, then `make doctor`. Both must pass. `./install.sh` reads the same list.
6. Record the tool in the progress entry for the step that needed it.

| `needed` | Meaning |
|---|---|
| `all` (the default) | Everyone, and CI |
| `dev` | Developers only. Setup and doctor skip it on a CI machine |
| `optional` | Nobody must have it. Doctor shows it; setup never installs it |

A system library that a tool needs to start (`libatomic` for Node.js on Linux) has `kind: library` and `base: true`. It has no command: its `verify` finds the library (`ldconfig -p`, then the file) and prints a version, so `bootstrap.sh` does not look for it; `./install.sh` installs it in its first step with `sudo_install`. Its `install_by_manager` gives, for Linux, the line a person runs with each package manager (`apt-get`, `dnf`, `zypper`, `pacman`, `apk`); the first one this machine has is shown, else `install`.

A tool that only one product part needs (the backend's or the frontend's packages, the browser) also has `part: backend` or `part: frontend`. Setup and doctor skip it when `PRODUCT_PARTS` in `.factory/config.env` does not name that part, as in a project the installer set up. With no `config.env`, it is needed.

Three fields are for the installer (`./install.sh`). All are optional:

| Field | Meaning |
|---|---|
| `sudo_install` | Only for a tool with `base: true`. The commands that need administrator rights, as a list for `linux`. Write them without `sudo`: the installer adds it, and leaves it out for root |
| `system_packages` | For a tool the factory installs itself that also needs system packages (the browser). One command for `linux`, written without `sudo`. The tool's `verify` exits with 3 when it is there but cannot start. `./install.sh` then shows the command, asks once and runs it with sudo; as root it asks nothing. `make doctor` tells a person to run `./install.sh` |
| `uninstall` | One command for Linux and one for macOS that removes the tool. Used only by `./install.sh --uninstall --tools`, and only for a tool the installer itself installed |

An AI tool is named by a setup: the field `needs` in `factory/ai-tools/setups.yaml` holds the tool's name from this list.

Never put a secret in the tool list. List the **names** of the settings a tool needs under `settings`; the values go in `.env`, which is not committed.

Downloaded tools are tested on Linux x86-64 and macOS on Apple chips.
