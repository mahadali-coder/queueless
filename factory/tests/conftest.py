import os
import sys
from pathlib import Path

import pytest

import parallel_tests
from gate_helpers import git
from starter_only import is_starter

# The adapters are not in factory/scripts/. Tests import their modules by name.
for folder in sorted((Path(__file__).resolve().parents[1] / "ai-tools").iterdir()):
    if folder.is_dir():
        sys.path.insert(0, str(folder))
# The shared readiness rules (factory/taskqueue/). pyproject.toml names the folder too, but in CI
# the gate runs with main's pyproject.toml (GATE_FILES), which may not name it yet.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "taskqueue"))
# The package `setup` (factory/setup/), the code of ./factory-setup.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def no_background_git_work(environ) -> None:
    """Switch off git's own maintenance for every git call of the tests (issue #386).

    A new git (2.54 on macOS) packs the objects of a commit in the background. A local clone
    that starts at once copies loose objects that vanish under it, and fails now and then. The
    setting is added after any that the machine already hands over in GIT_CONFIG_*."""
    try:
        count = int(environ.get("GIT_CONFIG_COUNT", "0") or "0")
    except ValueError:
        count = 0
    held = {environ.get(f"GIT_CONFIG_KEY_{at}") for at in range(count)}
    for key in ("maintenance.auto", "gc.auto"):
        if key not in held:
            environ[f"GIT_CONFIG_KEY_{count}"] = key
            environ[f"GIT_CONFIG_VALUE_{count}"] = "false" if key == "maintenance.auto" else "0"
            count += 1
    environ["GIT_CONFIG_COUNT"] = str(count)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    """xdist on with `-n auto`, from here and not from pyproject.toml (issue #388): this file
    comes with the change, so it always matches the change's lock."""
    parallel_tests.switch_on(config.option, config.pluginmanager.hasplugin("xdist"))


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_auto_num_workers(config):
    """`-n auto` (factory/pyproject.toml): parallel only with spare cores, TEST_WORKERS wins
    (issue #388, parallel_tests.py). 0 runs the tests serially."""
    try:
        return parallel_tests.workers(os.environ, parallel_tests.machine_cpus(),
                                      parallel_tests.machine_load())
    except parallel_tests.WorkersError as error:
        raise pytest.UsageError(str(error)) from None


def pytest_configure(config):
    no_background_git_work(os.environ)
    # The number of workers is chosen by now (pytest_cmdline_main). A test that starts pytest
    # itself runs it serially, whatever environment it builds from this one (issue #388).
    os.environ[parallel_tests.SETTING] = "0"
    # Named in pyproject.toml too; in CI the gate runs with main's pyproject.toml (GATE_FILES),
    # which may not name them yet.
    config.addinivalue_line(
        "markers", "starter_only: pins the starter's own README, LICENSE or owner placeholders; "
        "skipped in a project")
    config.addinivalue_line(
        "markers", "project_values: reads what set-up writes into a project (issue #382)")


# The tests that read what set-up writes into a project (issue #382), one node id per line. They
# get the mark `project_values`: on a first push whose control files equal the starter release,
# only they run. test_project_values.py fails when a test that reads those files is missing here.
PROJECT_VALUES = Path(__file__).with_name("project_values.txt")


def project_value_ids() -> set[str]:
    try:
        text = PROJECT_VALUES.read_text(encoding="utf-8")
    except OSError:
        return set()
    return {line.strip() for line in text.splitlines()
            if line.strip() and not line.startswith("#")}


def node_id(item) -> str:
    """`factory/tests/<file>::[<Class>::]<test>`, as the list writes it (no parameters)."""
    factory = Path(__file__).resolve().parents[1]
    try:
        name = f"factory/{Path(item.path).resolve().relative_to(factory).as_posix()}"
    except ValueError:
        name = Path(item.path).name
    test = getattr(item, "originalname", None) or item.name
    return "::".join([name, *([item.cls.__name__] if item.cls else []), test])


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """The mark first, so `-m project_values` sees it; then the starter_only skips."""
    listed = project_value_ids()
    for item in items:
        if node_id(item) in listed:
            item.add_marker(pytest.mark.project_values)
    skip_starter_only(items)


def skip_starter_only(items):
    top = Path(__file__).resolve().parents[2]
    if is_starter(top):
        return
    skip = pytest.mark.skip(reason="starter's own text; a project changes it")
    for item in items:
        if item.get_closest_marker("starter_only"):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    # Inside a git hook, GIT_* variables point at the real repository.
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "CI", "CHECK_BASE",
                 "FACTORY_TASK_ID", "FACTORY_RUN_ID", "FACTORY_SESSION_ID", "FACTORY_ACTOR",
                 "FACTORY_GUARD_CONTROL", "FACTORY_COMPAT_TRACE", "FACTORY_ROOT",
                 "CLAUDE_PROJECT_DIR", "QWEN_PROJECT_DIR", "FACTORY_PROJECT_DIR",
                 "LOCAL_API_KEY", "FACTORY_SETUP", "FACTORY_BASE", "FACTORY_JOB_CHECKS",
                 "FACTORY_LOCAL_ENV", "OPENCODE_MODEL",
                 # Set by ./factory-setup or a person's shell; a full check outside CI with
                 # PYTHONPATH set says it keeps no pass stamp (#421).
                 # The wrappers' saved copies of the person's environment (#422).
                 "PYTHONPATH", "FACTORY_PERSON_PYTHONPATH", "FACTORY_PERSON_PATH",
                 "FACTORY_PERSON_VIRTUAL_ENV", "FACTORY_PERSON_UV",
                 "FACTORY_PERSON_UV_RUN_RECURSION_DEPTH", "FACTORY_PERSON_LC_CTYPE",
                 "FACTORY_ORIGINAL_PATH", "FACTORY_INSTALLED_UV",
                 # Set when the tests run from a Claude Code shell; `make next` refuses there.
                 "CLAUDECODE",
                 "KIND", "INPUT", "MARK", "WEEK", "REPORT_DIR",
                 "ROADMAP_FILE", "PR_EVENTS", "BILLING", "INFRA_COSTS_FILE",
                 "BUDGET_DAY_USD", "BUDGET_WEEK_USD", "RUN_MAX_USD", "API_PORT", "WEB_PORT",
                 # A CI job's own temp folder holds the real event's facts.
                 "RUNNER_TEMP", "ISSUE_FACTS",
                 # The tests run inside CI's gate step: its summary, event and gate run belong
                 # to that job, and a test that ran the gate would write made-up rows there.
                 "GITHUB_STEP_SUMMARY", "EVENT", "FACTORY_GATE_RUN",
                 "GITHUB_ACTIONS", "FACTORY_GATE_OUTPUT"):
        monkeypatch.delenv(name, raising=False)


FACTORY = Path(__file__).resolve().parents[1]


@pytest.fixture(params=["person", "ci", "set-up child"])
def machine(request, monkeypatch):
    """#422: a test that wants no output from the gate runs three ways. "person": no CI, so a
    passing full check keeps a pass stamp (issue #399). "ci": CI=1, no stamp. "set-up child":
    the environment ./factory-setup hands to what it starts (#421): the wrapper's PYTHONPATH and
    what `uv run` adds (its venv first on PATH, VIRTUAL_ENV, UV, UV_RUN_RECURSION_DEPTH, the
    coerced LC_CTYPE), with the person's own values kept aside as the wrapper keeps them, then
    set-up's own give-back (setup.main), as its main() runs it first. 1.0.11's note "no pass
    stamp kept" reached a person's first push while CI stayed green."""
    if request.param == "ci":
        monkeypatch.setenv("CI", "1")
    if request.param == "set-up child":
        from setup import main as setup_main

        import child_env
        venv = FACTORY / ".venv"
        person_path = os.environ["PATH"]
        for name in child_env.PERSON_NAMES:
            value = os.environ.get(name)
            monkeypatch.setenv(f"{child_env.PERSON_PREFIX}{name}",
                               "unset" if value is None else f"set:{value}")
        handed = {"PYTHONPATH": f"{FACTORY}:{FACTORY / 'scripts'}",
                  "PATH": f"{venv / 'bin'}:{person_path}", "VIRTUAL_ENV": str(venv),
                  "UV": "/usr/local/bin/uv", "UV_RUN_RECURSION_DEPTH": "1",
                  "LC_CTYPE": "C.UTF-8"}
        for name, value in handed.items():
            monkeypatch.setenv(name, value)
        setup_main.give_back_the_persons_environment()
        for name in child_env.PERSON_NAMES:
            assert f"{child_env.PERSON_PREFIX}{name}" not in os.environ
    return request.param


@pytest.fixture
def repo(tmp_path):
    """A small git repository on main with one recorded step."""
    root = tmp_path / "repo"
    (root / "progress").mkdir(parents=True)
    (root / "progress" / "step-index.txt").write_text("P1-S1\n")
    (root / "a.txt").write_text("sample\n")
    (root / ".gitignore").write_text(".factory/log/\n.env\n")
    git(tmp_path, "init", "-q", "-b", "main", "repo")
    git(root, "config", "user.email", "dev@example.org")
    git(root, "config", "user.name", "Dev")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Start", "-m", "Step: P1-S1")
    return root


@pytest.fixture
def tree(repo):
    """`repo` with folders a, b, c and docs on main; then a branch `feature`. For the tests of
    the gate parts and stages."""
    for name in ("a/x.go", "a/y.go", "b/z.go", "c/w.go", "docs/x.md", "go.mod"):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"// {name}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Folders", "-m", "Step: P1-S1")
    git(repo, "checkout", "-q", "-b", "feature")
    return repo


@pytest.fixture
def project(tmp_path):
    """A project with two comparison tasks, for the tests of make eval-models."""
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "config.env").write_text("")
    folder = root / "tasks"
    for number in range(2):
        (folder / f"x{number}" / "start").mkdir(parents=True)
        (folder / f"x{number}" / "start" / "a.txt").write_text("old\n")
        (folder / f"x{number}" / "check.sh").write_text("grep -q new a.txt\n")
        (folder / f"x{number}" / "task.yaml").write_text(
            f"id: x{number}\nkind: unit-test\nheld_out: {'true' if number else 'false'}\n"
            "instruction: do zebracorn" "quill\n")
    return root


@pytest.fixture(autouse=True)
def setup_harness_installed(request, monkeypatch):
    """The set-up tests never look a harness up on PATH and never install one (#365), nor a
    plugin of one (#453)."""
    if request.module.__name__.rpartition(".")[2].startswith("test_setup"):
        from setup_fakes import harness_installed
        harness_installed(monkeypatch)
        # Nor an AI tool plugin (#453): no AI tool is on PATH unless a test says so.
        from setup import machine
        monkeypatch.setattr(machine, "which", lambda program: None)
