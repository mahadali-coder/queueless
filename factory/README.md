# factory

The factory layer: check scripts, checkers, the tool list and setup scripts. Works for any project.

To place this layer into another repository: `factory/install --tool <tools> --repo <path>`. See `docs/guides/installing-into-a-repo.md`. Its make targets are in `factory.mk`; its version is `VERSION`, and its changes are in `CHANGELOG.md`. A change to the factory layer adds a file `factory/changelog.d/<issue>-<short-name>.md`, with one line that starts with `- ` (the gate checks it here; a line under `Unreleased` in `CHANGELOG.md` still counts). `make changelog-release VERSION=x.y.z WHICH=factory` moves the entries into `CHANGELOG.md`; a person bumps `VERSION` when releasing. To move a project to a newer version: `factory/install --upgrade`, see `docs/guides/upgrade.md`.
