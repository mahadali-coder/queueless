# Gotchas

Lessons learned the hard way. Newest first. One or two lines each.

Error lines and their fixes are in [troubleshooting.md](../guides/troubleshooting.md).

- On macOS the disk has no case: `(folder / "makefile").is_file()` is true for a lone `Makefile`. To ask for one exact name, read the folder's names (`os.listdir`). To ask whether two paths are one folder, use `samefile`, not their text.

- macOS has the BSD commands: no `stat -c`, `date -d`, `grep -P` or `timeout`, `sed -i` needs a suffix, and `true` is `/usr/bin/true`. Use Python instead. `factory/tests/test_portable_commands.py` fails on them.

- A new git (2.54) packs a commit's objects in the background, and a local `git clone` started at once can fail ("failed to copy file"). The factory tests switch that off (`conftest.py`); a script that commits and clones at once needs `--no-local` or `-c maintenance.auto=false`.

- A version in `factory/tools.yaml` must be in quotes. Without quotes, `3.10` is read as the number `3.1`.

- The gate in CI always uses the scripts from main. A pull request that edits `factory/scripts/` is judged by the old scripts. The same holds for `factory/pyproject.toml`: a change to the lint or type check rules takes effect only after it is merged.
