"""OWNERS.md: an owner role for every top folder and every control path, no person."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import guard

ROOT = Path(__file__).resolve().parents[2]
ROLES = {"project owner", "maintainers"}


def rows():
    found = {}
    for line in (ROOT / "OWNERS.md").read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        match = re.fullmatch(r"`([^`]+)`", cells[0]) if len(cells) >= 2 else None
        if match:
            found[match.group(1).strip("/").lower()] = cells[1]
    return found


def tracked_top_folders():
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True,
                           text=True, check=True).stdout.splitlines()
    return sorted({n.split("/", 1)[0] for n in names if "/" in n})


def test_every_top_folder_has_a_row_with_a_role():
    table = rows()
    for folder in tracked_top_folders():
        assert table.get(folder.lower()) in ROLES, folder


def test_every_control_dir_and_file_of_the_guard_has_a_row_with_a_role():
    table = rows()
    for name in (*guard.CONTROL_DIRS, *guard.CONTROL_FILES):
        assert table.get(name.strip("/").lower()) in ROLES, name


def test_every_path_of_codeowners_is_in_owners():
    table = rows()
    paths = [line.split()[0] for line in (ROOT / "CODEOWNERS").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    assert paths
    for path in paths:
        assert path.strip("/").lower() in table, path


def word_count(text: str, login: str) -> int:
    """How often the login stands as a whole word (case-insensitive; `-` and `_` join words)."""
    return len(re.findall(rf"(?<![\w-]){re.escape(login)}(?![\w-])", text, re.IGNORECASE))


def template_owners() -> str | None:
    """The OWNERS.md that set-up wrote from the template: the file of the first commit that
    holds it (set-up does not rewrite it, so it holds no person). None when git or that
    commit cannot be read, or the text does not look like the template (it has an @ or lacks
    a role)."""
    try:
        first = subprocess.run(
            ["git", "-C", str(ROOT), "log", "--diff-filter=A", "--format=%H", "--", "OWNERS.md"],
            capture_output=True, text=True, check=True).stdout.split()
        text = subprocess.run(["git", "-C", str(ROOT), "show", f"{first[-1]}:OWNERS.md"],
                              capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError, IndexError):
        return None
    return text if "@" not in text and all(role in text for role in ROLES) else None


def names_a_handle(text: str, handle: str, template: str | None) -> bool:
    """True when OWNERS.md names the login more often than the template does.

    The rule (issue #427): the login, as a whole word, may not appear more often in the
    project's OWNERS.md than in the template's text, which holds no person. A login that is an
    ordinary word the template already uses (`person`, `owner`, `team`, `maintainers`) passes
    unless the project writes it again; any added mention fails, in a link, a code span, a list
    item, a table cell or prose. Without the template text, any whole-word mention fails."""
    return word_count(text, handle) > (word_count(template, handle) if template else 0)


def owners_problem(text: str, codeowners: str, template: str | None = None) -> str:
    """What is wrong with OWNERS.md against CODEOWNERS ("" when nothing)."""
    if "@" in text:
        return "OWNERS.md holds an @"
    for role in ROLES:
        if role not in text:
            return f"OWNERS.md lacks the role {role}"
    for handle in re.findall(r"@([\w-]+)", codeowners):
        if names_a_handle(text, handle, template):
            return f"OWNERS.md names the handle {handle}"
    return ""


def test_owners_names_roles_only_no_handle_and_no_person():
    problem = owners_problem((ROOT / "OWNERS.md").read_text(),
                             (ROOT / "CODEOWNERS").read_text(), template_owners())
    assert not problem, problem


@pytest.mark.parametrize("login", ["person", "owner", "team", "maintainers"])
def test_a_login_that_is_a_role_word_passes_on_a_fresh_project(tmp_path, login):
    assert fresh_project_result(tmp_path, login) == 0


@pytest.mark.parametrize("login,where", [
    ("alice-dev", "A line: @alice-dev"),
    ("alice-dev", "| `docs/` | alice-dev | Guides |"),
    ("alice-dev", "alice-dev"),
    ("alice-dev", "[me](https://github.com/alice-dev)"),
    ("alice-dev", "Ask `alice-dev` for access"),
    ("alice-dev", "- alice-dev (lead)"),
    ("alice-dev", "Owner: Alice-Dev."),
    ("person", "| `docs/` | person | Guides |"),
    ("owner", "`owner`"),
    ("team", "- team (lead)"),
    ("maintainers", "[maintainers](https://github.com/maintainers)"),
])
def test_a_real_handle_written_into_owners_fails_on_a_fresh_project(tmp_path, login, where):
    assert fresh_project_result(tmp_path, login, where) != 0


def test_without_the_template_text_any_mention_of_the_login_fails():
    text = (ROOT / "OWNERS.md").read_text()
    assert owners_problem(text, "/x @person\n", None)
    assert not owners_problem(text, "/x @person\n", text)


def fresh_project_result(tmp_path: Path, login: str, extra: str = "") -> int:
    """Run the OWNERS test on a project with this login in CODEOWNERS: a git repository whose
    first commit holds the starter's OWNERS.md (the template), then `extra` added to it."""
    tests = tmp_path / "factory" / "tests"
    tests.mkdir(parents=True)
    shutil.copy(Path(__file__), tests / "test_owners.py")
    template = (ROOT / "OWNERS.md").read_text()
    (tmp_path / "OWNERS.md").write_text(template)
    (tmp_path / "CODEOWNERS").write_text(f"/factory/  @{login}\n/Makefile  @{login}\n")
    for command in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "-c",
                     "core.hooksPath=/dev/null", "commit", "-qm", "Start"]):
        subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)
    if extra:
        (tmp_path / "OWNERS.md").write_text(template + f"\n{extra}\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "factory" / "scripts")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", os.devnull,
         "--rootdir", str(tmp_path), "-p", "no:xdist",
         f"{tests / 'test_owners.py'}::test_owners_names_roles_only_no_handle_and_no_person"],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False)
    return done.returncode


@pytest.mark.starter_only
def test_the_readme_links_to_owners():
    assert "OWNERS.md" in (ROOT / "README.md").read_text()
