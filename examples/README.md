# examples

One folder per example module: its manifest, its README and any sample data. `make new-project NAME=<name>` removes them (it deletes files; see "Start a real project" in `docs/guides/code-skeleton.md`). After it, this folder holds only this file, until a module of your own gets its folder here.

- `<name>/manifest.yaml` lists everything that belongs to the module: its paths, its registry lines, and the dependency group, packages and settings it added. See "A module" in `docs/guides/code-skeleton.md` for the keys.
- `<name>/README.md` says what the module shows and how to remove it by hand.
- `uv run --project factory python factory/scripts/manifest.py check` reads every manifest and prints each problem.
