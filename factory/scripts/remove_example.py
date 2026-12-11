"""Remove the example modules a new project kept as a reference. THIS DELETES FILES.

  remove_example.py   removes every example module that `examples/*/manifest.yaml` lists, with
                      its spec `docs/specs/<name>.md`, the way the reset of `make new-project`
                      does, then makes the API description and the lock files again

`./factory-setup` keeps the example module by default, so the first feature has working code to
copy. Run `make remove-example` once that feature is in. The tree must be clean, as for the
reset. The script never commits; git is the undo: `git reset --hard && git clean -fd`.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import new_project as np
import progress_check


def next_lines(root: Path) -> list[str]:
    """The commit to make; a Step line only where the project keeps a step record (#333)."""
    commit = '  git add -A && git commit -m "Remove the example module"'
    if progress_check.record_setting(root, "STEP_RECORD") == "on":
        return ["Next: commit the result with the Step line of your task:",
                commit + ' -m "Step: <your step ID>"']
    return ["Next: commit the result:", commit]


def run(root: Path, *, call: np.Call = np.subprocess_call) -> int:
    """0 when done or nothing to do, 2 when stopped."""
    root = root.resolve()
    try:
        problems, manifests = np.tree_problems(root)
    except Exception as error:  # noqa: BLE001 - nothing has changed yet; say why and stop
        problems, manifests = [f"the checks could not be made ({type(error).__name__}: "
                               f"{error})"], []
    if problems:
        for line in problems:
            np._say(f"  {line}")
        np._say("Nothing was changed.")
        return 2
    if not manifests:
        np._say("No example module to remove.")
        return 0
    removed: list[str] = []

    def command(words: list[str]) -> None:
        np._say("  run: " + " ".join(words))
        code = call(words, root)
        if code != 0:
            raise np.StepError(f"`{' '.join(words)}` ended with exit code {code}")

    try:
        np._remove_modules(root, manifests, removed)
        # As in the reset: the API description first, then the locks.
        command(["make", "api-client"])
        command(["uv", "lock", "--project", "backend"])
        if any(manifest.frontend_packages for manifest in manifests):
            command(["pnpm", "--config.ignore-pnpmfile=true", "--dir", "frontend", "install",
                     "--lockfile-only"])
    except (Exception, KeyboardInterrupt) as error:  # noqa: BLE001 - any failure stops
        reason = (str(error) if isinstance(error, np.StepError)
                  else "interrupted by the keyboard (Ctrl-C)"
                  if isinstance(error, KeyboardInterrupt) else f"{type(error).__name__}: {error}")
        np._say(f"Stopped: {' '.join(reason.split())}")
        np._say(f"To undo: {np.UNDO}")
        return 2
    np._say(f"Done. Removed {len(removed)} paths: {', '.join(removed)}.")
    np._say("The changes are not committed. Look at them with git status.")
    np._say(f"To undo: {np.UNDO}")
    for line in next_lines(root):
        np._say(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=np.DEFAULT_ROOT,
                        help="the repository (default: the one this script is in); for the "
                             "tests, or to try it on a copy")
    args = parser.parse_args(argv)
    return run(args.root)


if __name__ == "__main__":
    sys.exit(main())
