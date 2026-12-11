"""The factory and deploy tests pass on a project that setup has filled in (issue #323).

Setup writes real values into a few starter files: the owner in CODEOWNERS and the service file,
QUEUE_APPROVERS, the board, the README and the LICENSE. A test that still pins the starter's
placeholder fails on every new project (issues #316 and #321). This test copies the repository,
applies setup's own edit functions with real-looking values, and runs there every test that
reads one of those files. The tests find the repository from their own path
(`Path(__file__).parents[2]`), so a copy of the tree is the way to give them another one.
"""
import ast
import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from setup import starter_text as text

import install_record
import model_profiles
import new_project
from conftest import project_value_ids
from gate_helpers import git

# It guards the starter against tests that pin its placeholders; a project has its own values
# and may reshape these files, so it runs only in the starter.
pytestmark = [pytest.mark.starter_only, pytest.mark.project_values]

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ".factory/config.env"
FILLED = {CONFIG, "CODEOWNERS", "OWNERS.md", "deploy/service.yaml", "deploy/README.md",
          "README.md", "LICENSE"}
TEST_FOLDERS = ("factory/tests", "deploy/tests")
HERE = Path(__file__).name
# The DOCS_PATHS set-up writes into a new project (#363): its README and the docs/template files.
PROJECT_DOCS = "README.md docs/architecture.md docs/developer-guide.md docs/user-guide.md"


def _names_root(node: ast.AST, rooted: set[str]) -> bool:
    """True when the expression is the repository's top: a name bound to it, or parents[2]."""
    return (isinstance(node, ast.Name) and node.id in rooted) or "parents[2]" in ast.unparse(node)


def _path_of(node: ast.AST, rooted: set[str]) -> str | None:
    """`ROOT / "a" / "b.md"` gives "a/b.md"; anything else gives None."""
    parts: list[str] = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if not (isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)):
            return None
        parts.insert(0, node.right.value)
        node = node.left
    return "/".join(parts) if parts and _names_root(node, rooted) else None


def _is_one(name: object, names: frozenset[str], prefixes: tuple[str, ...]) -> bool:
    """One of `names`, or a path inside (or the folder of) one of `prefixes`."""
    return isinstance(name, str) and (name in names or any(
        name == prefix.rstrip("/") or name.startswith(prefix) for prefix in prefixes))


def _reads_filled(tree: ast.AST, rooted: set[str], readers: set[str], tainted: set[str],
                  names: frozenset[str] = frozenset(FILLED),
                  prefixes: tuple[str, ...] = ()) -> bool:
    for node in ast.walk(tree):
        if _is_one(_path_of(node, rooted), names, prefixes):
            return True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in readers and node.args
                and isinstance(node.args[0], ast.Constant)
                and _is_one(node.args[0].value, names, prefixes)):
            return True
        if isinstance(node, ast.Name) and node.id in tainted:
            return True
        if isinstance(node, ast.arg) and node.arg in tainted:
            return True  # a fixture that reads a filled file
    return False


@functools.cache
def find_tests_reading_filled_files(top: Path, names: frozenset[str] = frozenset(FILLED),
                                    prefixes: tuple[str, ...] = (),
                                    folders: tuple[str, ...] = TEST_FOLDERS) -> list[str]:
    """The node ids of every test that reads, directly or through a helper, a file setup fills
    (or another of `names` and `prefixes`)."""
    ids = []
    for folder in folders:
        for path in sorted((top / folder).glob("test_*.py")):
            if path.name == HERE:
                continue
            module = ast.parse(path.read_text(encoding="utf-8"))
            rooted = {"ROOT"}  # also when imported from another test module
            for node in module.body:
                if isinstance(node, ast.Assign) and (
                        _names_root(node.value, rooted) or "parents[" in ast.unparse(node.value)
                        or any(isinstance(n, ast.Name) and n.id in rooted
                               for n in ast.walk(node.value))):
                    rooted |= {t.id for t in node.targets if isinstance(t, ast.Name)}
            helpers = [node for node in module.body
                       if isinstance(node, ast.FunctionDef | ast.Assign)]
            readers = {node.name for node in helpers if isinstance(node, ast.FunctionDef)
                       and any(_names_root(n, rooted) for n in ast.walk(node))}
            named = [([node.name] if isinstance(node, ast.FunctionDef) else
                      [t.id for t in node.targets if isinstance(t, ast.Name)], node)
                     for node in helpers]
            named = [(names, node) for names, node in named
                     if names and not names[0].startswith("test_")]
            tainted: set[str] = set()
            for _ in range(5):  # helpers that use helpers
                for found, node in named:
                    if _reads_filled(node, rooted, readers, tainted, names, prefixes):
                        tainted.update(found)
            for node in module.body:
                tests = [(node.name, node)] if isinstance(node, ast.FunctionDef) else []
                if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                    tests = [(f"{node.name}::{f.name}", f) for f in node.body
                             if isinstance(f, ast.FunctionDef)]
                ids += [f"{folder}/{path.name}::{name}" for name, func in tests
                        if func.name.startswith("test_")
                        and _reads_filled(func, rooted, readers, tainted, names, prefixes)]
    return ids


# --- issue #380: a test that reads the live config.env through the factory's own code ----------
# A function such as spec_review_read.read takes `config=None` and then reads the repository's
# own .factory/config.env, which set-up fills with the project's values (DOCS_PATHS, the model
# profile, ...). A test that calls it without `config` passes in the starter and fails in every
# new project. Those tests run in the copy too.
SCRIPT_FOLDERS = ("factory/scripts", "factory/taskqueue", "factory/setup")
CONFIG_PARAMS = ("config", "config_file")


def _code_of(func: ast.FunctionDef) -> str:
    body = func.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]     # the docstring may name config.env without reading it
    return "\n".join(ast.unparse(node) for node in body)


def live_config_readers(top: Path) -> dict[tuple[str, str], tuple[str, int]]:
    """(module, function) -> (the config parameter, its position) for each factory function that
    reads the live config.env when that parameter is left out (None)."""
    found = {}
    for folder in SCRIPT_FOLDERS:
        for path in sorted((top / folder).glob("*.py")):
            module = ast.parse(path.read_text(encoding="utf-8"))
            for func in module.body:
                if not isinstance(func, ast.FunctionDef):
                    continue
                args = func.args
                plain = [*args.posonlyargs, *args.args]
                defaults = dict(zip([a.arg for a in plain][len(plain) - len(args.defaults):],
                                    args.defaults, strict=True))
                defaults |= {a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults,
                                                      strict=True) if d is not None}
                names = [a.arg for a in plain]
                for param in CONFIG_PARAMS:
                    default = defaults.get(param)
                    if (isinstance(default, ast.Constant) and default.value is None
                            and "config.env" in _code_of(func)):
                        place = names.index(param) if param in names else -1
                        found[(path.stem, func.name)] = (param, place)
    return found


def _calls_without_config(node: ast.AST, aliases: dict[str, str],
                          imported: dict[str, tuple[str, str]],
                          readers: dict[tuple[str, str], tuple[str, int]]) -> bool:
    for call in ast.walk(node):
        if not isinstance(call, ast.Call):
            continue
        func = call.func
        key = None
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
                and func.value.id in aliases:
            key = (aliases[func.value.id], func.attr)
        elif isinstance(func, ast.Name) and func.id in imported:
            key = imported[func.id]
        if key not in readers:
            continue
        param, place = readers[key]
        given = {k.arg for k in call.keywords} | ({param} if 0 <= place < len(call.args)
                                                  else set())
        if None in given or param not in given:     # None: **kwargs, counted as left out
            return True
    return False


@functools.cache
def find_tests_reading_live_config(top: Path) -> list[str]:
    """The node ids of every factory test that calls, directly or through a helper of its own
    module, a function of `live_config_readers` without its config."""
    readers = live_config_readers(top)
    modules = {module for module, _ in readers}
    ids = []
    for path in sorted((top / "factory/tests").glob("test_*.py")):
        if path.name == HERE:
            continue
        module = ast.parse(path.read_text(encoding="utf-8"))
        aliases: dict[str, str] = {}
        imported: dict[str, tuple[str, str]] = {}
        for node in ast.walk(module):
            if isinstance(node, ast.Import):
                aliases |= {(a.asname or a.name): a.name for a in node.names
                            if a.name in modules}
            elif isinstance(node, ast.ImportFrom) and node.module in modules:
                imported |= {(a.asname or a.name): (node.module, a.name) for a in node.names}
        if not aliases and not imported:
            continue
        helpers = {node.name: node for node in module.body if isinstance(node, ast.FunctionDef)
                   and not node.name.startswith("test_")}
        tainted = {name for name, node in helpers.items()
                   if _calls_without_config(node, aliases, imported, readers)}
        for _ in range(5):  # helpers that use helpers
            tainted |= {name for name, node in helpers.items()
                        if any(isinstance(n, ast.Name) and n.id in tainted
                               for n in ast.walk(node))}
        for node in module.body:
            tests = [(node.name, node)] if isinstance(node, ast.FunctionDef) else []
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                tests = [(f"{node.name}::{f.name}", f) for f in node.body
                         if isinstance(f, ast.FunctionDef)]
            ids += [f"factory/tests/{path.name}::{name}" for name, func in tests
                    if func.name.startswith("test_") and (
                        _calls_without_config(func, aliases, imported, readers)
                        or any(isinstance(n, ast.Name) and n.id in tainted
                               for n in ast.walk(func)))]
    return ids


def make_project(top: Path) -> None:
    """Setup's own edits with real-looking values, and the reset's rename of the project."""
    def edit(name: str, change) -> None:
        path = top / name
        path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")

    edit("CODEOWNERS", lambda old: text.set_codeowners(old, "@someone"))
    edit("deploy/service.yaml", lambda old: text.set_service_owners(old, "@someone"))
    edit("deploy/README.md", lambda old: text.set_service_owner_table(old, "@someone"))
    edit(CONFIG, lambda old: text.set_setting(old, "QUEUE_APPROVERS", "someone"))
    edit(CONFIG, lambda old: text.set_setting(old, "BOARD_OWNER", "some-org"))
    edit(CONFIG, lambda old: text.set_setting(old, "BOARD_PROJECT", "7"))
    edit("README.md", lambda _: text.readme_stub("shop"))
    edit("LICENSE", lambda _: text.licence_all_rights_reserved("Some One", 2026))
    edit("backend/pyproject.toml", lambda old: new_project.rename_pyproject(old, "shop"))
    # #380: the values set-up writes that differ from the starter's: the project's own docs
    # (README and the docs/template files, never docs/guides) and a model profile.
    for template in sorted((top / "docs/template").glob("*.md")):
        if not (top / "docs" / template.name).exists():
            shutil.copyfile(template, top / "docs" / template.name)
    edit(CONFIG, lambda old: text.set_setting(old, "DOCS_PATHS", PROJECT_DOCS))
    model_profiles.apply(top, "local")


def copy_tree(target: Path) -> None:
    listed = git(ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for name in sorted(set(listed.split("\0")) - {""}):
        source = ROOT / name
        if source.is_file() and not source.is_symlink():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
    git(target.parent, "init", "-q", "-b", "main", target.name)
    git(target, "add", "-A")
    git(target, "-c", "user.email=dev@example.org", "-c", "user.name=Dev",
        "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "Start", "-m", "Step: P1-S1")


def run_tests(top: Path, ids: list[str]) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTEST_"))}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           *ids], cwd=top, env=env, capture_output=True,
                          text=True, timeout=300)


def test_the_finder_sees_the_tests_that_read_filled_files():
    ids = find_tests_reading_filled_files(ROOT)
    assert "factory/tests/test_labels.py::test_config_has_queue_settings" in ids
    assert any(i.startswith("factory/tests/test_owners.py::") for i in ids)
    assert any(i.startswith("factory/tests/test_report.py::") for i in ids)  # imported ROOT
    assert any(i.startswith("deploy/tests/test_service_yaml.py::") for i in ids)
    assert not any(i.startswith("factory/tests/test_file_length.py::") for i in ids)


def test_the_tests_that_read_filled_files_pass_on_a_project(tmp_path):
    top = tmp_path / "shop"
    copy_tree(top)
    make_project(top)
    ids = find_tests_reading_filled_files(top)
    factory = [i for i in ids if i.startswith("factory/")]
    deploy = [i for i in ids if i.startswith("deploy/")]
    assert factory and deploy, "no test reads a filled file: the finder is broken"
    for part in (factory, deploy):
        result = run_tests(top, part)
        assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]


def test_the_project_values_differ_from_the_starters():
    from config_file import read_config
    starter = read_config(ROOT / CONFIG)
    assert sorted(f"docs/{t.name}" for t in (ROOT / "docs/template").glob("*.md")) == \
        PROJECT_DOCS.split()[1:], "set-up's DOCS_PATHS changed: change PROJECT_DOCS too"
    assert starter["DOCS_PATHS"] != PROJECT_DOCS
    assert model_profiles.differences(ROOT, "local"), "the starter already holds the local profile"


def test_the_live_config_finder_sees_the_tests_that_leave_config_out():
    assert ("spec_review_read", "read") in live_config_readers(ROOT)
    assert ("check", "main") in live_config_readers(ROOT)
    ids = find_tests_reading_live_config(ROOT)
    assert "factory/tests/test_spec_review_read.py::test_findings_need_quotes" in ids
    assert "factory/tests/test_spec_review_read.py::test_the_factorys_own_files_are_not_sent" \
        in ids
    assert not any(i.endswith("::test_too_large_docs_send_only_the_docs_the_change_touches")
                   for i in ids)     # it passes its own config


def test_the_tests_that_read_the_live_config_pass_on_a_project(tmp_path):
    top = tmp_path / "shop"
    copy_tree(top)
    make_project(top)
    ids = find_tests_reading_live_config(top)
    assert ids, "no test leaves config out: the finder is broken"
    result = run_tests(top, ids)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]


# --- issue #338: a test that reads the real clone's set-up state -------------------------------
# `./factory-setup` (factory/setup/main.py) always works on the repository it sits in. In a
# project that is set up (its first commit on origin/main), `--new` stops at once, so a test that
# calls it there and expects the stages fails, or passes on an empty list. The copy below looks
# like such a project, and every test that calls setup's main runs in it.

def _setup_main_names(module: ast.Module) -> set[str]:
    names = set()
    for node in ast.walk(module):
        if isinstance(node, ast.ImportFrom) and node.module == "setup":
            names |= {alias.asname or alias.name for alias in node.names if alias.name == "main"}
    return names


@functools.cache
def find_tests_calling_setup_main(top: Path) -> list[str]:
    """The node ids of every factory test that calls `main` of factory/setup/main.py."""
    ids = []
    for path in sorted((top / "factory/tests").glob("test_*.py")):
        if path.name == HERE:
            continue
        module = ast.parse(path.read_text(encoding="utf-8"))
        names = _setup_main_names(module)
        for node in module.body:
            if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
                continue
            if any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                   and call.func.attr == "main" and isinstance(call.func.value, ast.Name)
                   and call.func.value.id in names for call in ast.walk(node)):
                ids.append(f"factory/tests/{path.name}::{node.name}")
    return ids


def make_set_up(top: Path) -> None:
    """Setup's first commit (the project's name and a `Refs #` line) on origin/main."""
    git(top, "add", "-A")
    git(top, "-c", "user.email=dev@example.org", "-c", "user.name=Dev",
        "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "Start shop", "-m", "Refs #1")
    git(top, "update-ref", "refs/remotes/origin/main", "HEAD")


def test_the_setup_finder_sees_the_tests_that_call_setup_main():
    ids = find_tests_calling_setup_main(ROOT)
    assert ("factory/tests/test_setup_new_project.py::"
            "test_new_runs_the_machine_stages_then_the_local_ones") in ids
    assert any(i.startswith("factory/tests/test_setup_main.py::") for i in ids)
    assert not any(i.startswith("factory/tests/test_setup_first_push.py::") for i in ids)


def test_the_tests_that_call_setup_main_pass_in_a_project_that_is_set_up(tmp_path):
    from setup import state
    top = tmp_path / "shop"
    copy_tree(top)
    make_project(top)
    make_set_up(top)
    assert state.set_up_already(top), "the copy does not look set up"
    ids = find_tests_calling_setup_main(top)
    assert ids, "no test calls setup's main: the finder is broken"
    result = run_tests(top, ids)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]


# --- issue #382: the mark project_values -------------------------------------------------------
# On a new project's first push whose control files equal the starter release, the gate runs
# only the factory tests marked project_values (factory/tests/project_values.txt): those that
# read what set-up writes into a project. A test that reads one of those files and is not marked
# would never run there, so this fails until it is listed.

def set_up_files(top: Path) -> tuple[frozenset[str], tuple[str, ...]]:
    """What set-up writes, renames or deletes in a new project (first_push.expected_paths)."""
    from setup import first_push
    names = {*FILLED, *new_project.WRITTEN, new_project.CONFIG, *first_push.OWN_FILES,
             install_record.RECORD, *first_push._module_paths(top)}
    prefixes = ("examples/", f"{new_project.ENTRY_FOLDER}/", "progress/steps/",
                *(f"{path}/" for path in first_push._module_paths(top)))
    return frozenset(names), prefixes


def project_value_tests(top: Path) -> list[str]:
    names, prefixes = set_up_files(top)
    return sorted({*find_tests_reading_filled_files(top, names, prefixes, ("factory/tests",)),
                   *find_tests_reading_live_config(top), *find_tests_calling_setup_main(top)})


def _marked(node: ast.AST) -> bool:
    return any("project_values" in ast.unparse(item)
               for item in getattr(node, "decorator_list", []))


def all_factory_tests(top: Path) -> dict[str, bool]:
    """Every test of factory/tests, by the list's node id: is it marked in its source?"""
    found = {}
    for path in sorted((top / "factory/tests").glob("test_*.py")):
        module = ast.parse(path.read_text(encoding="utf-8"))
        whole = any(isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
            and "project_values" in ast.unparse(node.value) for node in module.body)
        for node in module.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                found[f"factory/tests/{path.name}::{node.name}"] = whole or _marked(node)
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                for func in node.body:
                    if isinstance(func, ast.FunctionDef) and func.name.startswith("test_"):
                        found[f"factory/tests/{path.name}::{node.name}::{func.name}"] = (
                            whole or _marked(node) or _marked(func))
    return found


def test_every_test_that_reads_project_values_carries_the_mark():
    listed, tests = project_value_ids(), all_factory_tests(ROOT)
    missing = [i for i in project_value_tests(ROOT)
               if i not in listed and not tests.get(i)]
    assert not missing, ("these tests read what set-up writes into a project; add them to "
                         "factory/tests/project_values.txt:\n" + "\n".join(missing))


def test_every_listed_test_is_there():
    tests = all_factory_tests(ROOT)
    gone = sorted(i for i in project_value_ids() if i not in tests)
    assert not gone, "factory/tests/project_values.txt names tests that are gone:\n" + \
        "\n".join(gone)


def test_the_finder_of_set_up_files_sees_more_than_the_filled_ones():
    ids = project_value_tests(ROOT)
    assert "factory/tests/test_labels.py::test_config_has_queue_settings" in ids
    assert "factory/tests/test_spec_review_read.py::test_findings_need_quotes" in ids
    assert any(i.startswith("factory/tests/test_setup_main.py::") for i in ids)
    assert not any(i.startswith("deploy/") for i in ids)


def test_the_mark_reaches_pytest(tmp_path):
    # The list gives the mark at collection: `-m project_values` selects the listed tests.
    listed = sorted(project_value_ids())
    sample = [i for i in listed if i.startswith("factory/tests/test_labels.py::")]
    assert sample, "test_labels.py has no listed test: pick another sample"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTEST_"))}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "--collect-only", "-m", "project_values",
                           "factory/tests/test_labels.py"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    # The node ids are read from factory/, where pyproject.toml is.
    selected = {f"factory/{line.split('[')[0]}" for line in done.stdout.splitlines()
                if "::" in line}
    assert selected == set(sample)
