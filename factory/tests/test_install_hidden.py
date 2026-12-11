"""The advice for files the project's ignore rules hide (issue #264). A rule such as `.claude/`
excludes a whole folder, and git cannot take back a file inside an excluded folder: the advice
must give lines that work. A rule that names the file itself (`*.env`) keeps the old advice."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from install_helpers import ROOT, git, install, plain_project


def committed(target: Path) -> None:
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", "ignore rules\n\nStep: P0-S2")


def ignore(target: Path, lines: str) -> None:
    with (target / ".gitignore").open("a", encoding="utf-8") as out:
        out.write(lines)


def hidden_of(out: str) -> list[str]:
    return [line.split()[1].rstrip(":") for line in out.splitlines()
            if line.startswith("hidden ")]


def advice_of(out: str) -> list[str]:
    """The ignore lines the installer tells a person to add: indented, `!` or `/` first."""
    return [line.strip() for line in out.splitlines() if line.startswith(("  !", "  /"))]


def still_ignored(target: Path, paths: list[str]) -> list[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    done = subprocess.run(["git", "-C", str(target), "check-ignore", "--stdin", "-z"],
                          input="\0".join(paths) + "\0", capture_output=True, text=True,
                          check=False, env=env)
    assert done.returncode in (0, 1), done.stderr
    return [item for item in done.stdout.split("\0") if item]


def follow(target: Path, out: str) -> list[str]:
    """Add the printed lines to .gitignore, as the advice says; give what git still hides."""
    hidden = hidden_of(out)
    assert hidden
    ignore(target, "\n".join(advice_of(out)) + "\n")
    return still_ignored(target, hidden)


def test_a_whole_ignored_folder_gets_advice_that_works(tmp_path):
    target = plain_project(tmp_path)
    ignore(target, ".claude/\n*.env\n")
    committed(target)
    code, out, _ = install(target)
    assert code == 1
    assert "hidden .claude/settings.json" in out
    assert "!/.factory/config.env" in out                    # the file rule: as before
    assert "/.claude/*" in advice_of(out)
    assert ".claude/" in out and "cannot" in out             # it says why a lone ! fails
    assert follow(target, out) == []
    code, again, _ = install(target)
    assert code == 0 and "hidden" not in again


def test_a_folder_hidden_by_the_global_ignore_file_gets_advice_that_works(tmp_path):
    target = plain_project(tmp_path)
    excludes = tmp_path / "global-ignore"
    excludes.write_text(".claude\n", encoding="utf-8")
    git(target, "config", "core.excludesFile", str(excludes))
    code, out, _ = install(target)
    assert code == 1 and "hidden .claude/settings.json" in out
    assert follow(target, out) == []
    code, again, _ = install(target)
    assert code == 0 and "hidden" not in again


def test_a_rule_that_names_the_file_keeps_the_old_advice(tmp_path):
    target = plain_project(tmp_path)
    ignore(target, "*.env\n")
    committed(target)
    code, out, _ = install(target)
    assert code == 1
    # The model profiles (factory/profiles/*.env, #365) are named the same way.
    profiles = [f"!/factory/profiles/{name}.env" for name in ("frontier", "hybrid", "local")]
    assert advice_of(out) == ["!/.factory/config.env", *profiles]
    assert ("These files are hidden by the project's ignore rules, so git will not commit them.\n"
            "Add an exception to .gitignore, outside the factory block, or change the rule:\n"
            "  !/.factory/config.env\n") in out
    assert follow(target, out) == []


def test_the_install_guide_explains_a_whole_ignored_folder():
    text = (ROOT / "docs/guides/installing-into-a-repo.md").read_text(encoding="utf-8")
    section = text.split("**Files your ignore rules hide.**", 1)[1].split("\n**", 1)[0]
    assert "!/.claude/\n" in section and "/.claude/*\n" in section
    assert "global ignore file" in section and "cannot take back" in section
