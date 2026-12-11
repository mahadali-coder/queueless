"""No GNU-only command or flag in what the factory runs (issue #386).

macOS has the BSD commands: `stat -c`, `sed -i` without a suffix, `date -d`, `readlink -f`
(before macOS 12.3), `grep -P` and `timeout` are not there, and `true` is `/usr/bin/true`. CI
runs on Linux, where all of them work, so only this test keeps them out. Use Python (`os.stat`,
`os.path.realpath`, `datetime`, `shutil.which`) or a form both systems have.

Only the factory's own files are read: `factory/`, `install.sh`, `bootstrap.sh`,
`factory-setup` and the two hooks the factory brings. A project's own Makefile, scripts and
hooks are not.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Between a command and its flag: spaces (shell) or `", "` (a Python list of words).
GAP = r"""(?:\s+|["']\s*,\s*["'])"""
END = r"""(?=["'\s]|$)"""

RULES = {
    "stat -c": re.compile(rf"\bstat{GAP}(?:-c|--format|--printf)\b"),
    "sed -i without a suffix": re.compile(
        rf"\bsed{GAP}(?:-[En]{GAP})?(?:-i{END}|--in-place\b)"),
    "date -d": re.compile(rf"\bdate{GAP}(?:-u{GAP})?(?:-d{END}|--date\b)"),
    "readlink -f": re.compile(rf"\breadlink{GAP}(?:-[a-z]*[fem]|--canonicalize)"),
    "grep -P": re.compile(rf"\bgrep{GAP}-[A-Za-z]*P"),
    "timeout": re.compile(r"""\btimeout\s+(?:-\S+\s+(?:[A-Z]+\s+)?)*\d|\[\s*["']timeout["']\s*,"""),
    "/bin/true": re.compile(r"(?<![\w/.])/bin/(?:true|false)\b"),
}

ENDINGS = {".sh", ".py", ".mk", ".yaml", ".yml", ".toml", ""}
SKIPPED_FOLDERS = {".venv", "__pycache__", "node_modules", ".pytest_cache", ".ruff_cache"}
# Only the factory's own files. A project's Makefile and any hook it adds are the project's:
# what it runs there is its own choice, and must not fail the factory's tests.
OWN_FILES = ("install.sh", "bootstrap.sh", "factory-setup", ".githooks/pre-commit",
             ".githooks/pre-push")

# Command lines as data, not as commands: the guard's word lists and the cases of its tests.
DATA = re.compile(r"factory/scripts/guard(_secrets)?\.py|factory/tests/test_guard\w*\.py")

# (file, rule): why this one is not a fault on macOS.
ALLOWED = {
    ("factory/scripts/doctor.py", "/bin/true"):
        "the Codex sandbox note runs on Linux only (it returns first on any other system)",
    ("factory/tests/test_doctor.py", "/bin/true"):
        "the words of that Linux-only command, given to a fake",
    ("factory/tests/test_acceptance.py", "/bin/true"):
        "a made-up answer of a fake `which`; nothing runs it",
}


def scanned_files(root: Path = ROOT) -> list[Path]:
    found = [root / name for name in OWN_FILES if (root / name).is_file()]
    top = root / "factory"
    for path in sorted(top.rglob("*")) if top.is_dir() else ():
        parts = set(path.relative_to(root).parts)
        if path.is_file() and path.suffix in ENDINGS and not parts & SKIPPED_FOLDERS:
            found.append(path)
    return found


def faults(text: str) -> list[tuple[int, str]]:
    """(line number, rule) for every GNU-only command in `text`. A comment line is not read."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        found.extend((number, rule) for rule, pattern in RULES.items() if pattern.search(line))
    return found


def all_faults(root: Path = ROOT) -> dict[tuple[str, str], list[int]]:
    found: dict[tuple[str, str], list[int]] = {}
    for path in scanned_files(root):
        name = path.relative_to(root).as_posix()
        if DATA.fullmatch(name) or path == Path(__file__).resolve():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue                                    # not a text file
        for number, rule in faults(text):
            found.setdefault((name, rule), []).append(number)
    return found


@pytest.mark.parametrize(("line", "rule"), [
    ('stat -c %a "$file"', "stat -c"),
    ('subprocess.run(["stat", "-c", "%a", path])', "stat -c"),
    ("stat --format=%s f", "stat -c"),
    ("sed -i s/a/b/ f", "sed -i without a suffix"),
    ("sed -i '' s/a/b/ f", "sed -i without a suffix"),
    ("sed -E -i s/a/b/ f", "sed -i without a suffix"),
    ('run(["sed", "-i", "s/a/b/", name])', "sed -i without a suffix"),
    ('day=$(date -d yesterday +%F)', "date -d"),
    ("date -u -d @0", "date -d"),
    ('date --date="1 day ago"', "date -d"),
    ("sed --in-place s/a/b/ f", "sed -i without a suffix"),
    ("sed --in-place=.bak s/a/b/ f", "sed -i without a suffix"),    # BSD sed has no long form
    ("readlink --canonicalize x", "readlink -f"),
    ('["readlink", "--canonicalize-existing", name]', "readlink -f"),
    ('real=$(readlink -f -- "$uv")', "readlink -f"),
    ("readlink -e x", "readlink -f"),
    ('["readlink", "-f", name]', "readlink -f"),
    ("grep -P '\\d+' f", "grep -P"),
    ("grep -oP 'x' f", "grep -P"),
    ("timeout 5 make test", "timeout"),
    ("timeout -s KILL 60 make test", "timeout"),
    ('subprocess.run(["timeout", "5", "make"])', "timeout"),
    ('uv.write_bytes(Path("/bin/true").read_bytes())', "/bin/true"),
    ("exec /bin/false", "/bin/true"),
])
def test_a_gnu_only_command_is_found(line, rule):
    assert (1, rule) in faults(line)


@pytest.mark.parametrize("line", [
    "sed -i.bak s/a/b/ f",
    "sed -n 's/^UV_VERSION := //p' factory.mk",
    'mode = stat.S_IMODE(os.stat(folder).st_mode)',
    "stat -f %Lp f",
    "date +%s",
    "date -u +%FT%TZ",
    'link=$(readlink -- "$real")',
    "grep -q workspace pyproject.toml",
    "grep -E 'a|b' f",
    "done = run(command, timeout=15, check=False)",
    'kw.setdefault("timeout", 60)',
    "the timeout of 60 seconds",
    'handler["timeout"] == 900',
    "/usr/bin/true",
    "# stat -c is GNU only; so is /bin/true",
])
def test_a_portable_line_is_not_found(line):
    assert faults(line) == []


def test_the_files_the_factory_runs_are_read():
    names = {path.relative_to(ROOT).as_posix() for path in scanned_files()}
    assert {"factory/factory.mk", "factory/tools.yaml", "factory/install",
            "factory/scripts/check.sh", "factory/scripts/install_repo.py",
            "factory/ai-tools/claude-code/hook.sh", "factory/tests/conftest.py"} <= names
    assert not [name for name in names if ".venv/" in name or "__pycache__" in name]


def test_a_projects_own_makefile_and_hooks_are_not_read(tmp_path):
    # A project may run GNU-only commands in its own files; that is not the factory's to judge.
    for name, text in (("Makefile", "fix:\n\tsed -i s/a/b/ f\n"),
                       (".githooks/commit-msg", "#!/bin/sh\ntimeout 5 true\n"),
                       ("scripts/own.sh", "stat -c %a f\n"),
                       (".githooks/pre-push", "#!/bin/sh\nexec factory/scripts/check.sh\n"),
                       ("install.sh", "#!/bin/sh\n"),
                       ("factory/scripts/x.sh", "grep -P x f\n")):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    names = {path.relative_to(tmp_path).as_posix() for path in scanned_files(tmp_path)}
    assert names == {".githooks/pre-push", "install.sh", "factory/scripts/x.sh"}
    assert all_faults(tmp_path) == {("factory/scripts/x.sh", "grep -P"): [1]}


def test_no_gnu_only_command_in_what_the_factory_runs():
    found = {key: lines for key, lines in all_faults().items() if key not in ALLOWED}
    assert not found, "\n".join(
        f"{name}:{lines[0]}: {rule} is GNU only; macOS does not have it (see this test's top)"
        for (name, rule), lines in sorted(found.items()))


def test_every_exception_is_still_needed():
    found = all_faults()
    assert not [key for key in ALLOWED if key not in found]
