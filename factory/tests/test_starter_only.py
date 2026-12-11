"""The tests marked `starter_only` pin the starter's own README, LICENSE and owner placeholders.
In a project that changed them they are skipped, so the project's gate stays green."""
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from starter_only import is_starter

ROOT = Path(__file__).resolve().parents[2]

# Every file that holds a marked or split test (the factory side). This file is not in it.
FACTORY_FILES = [
    "test_licence_notice.py", "test_owners.py", "test_weekly_review_guide.py",
    "test_setups.py", "test_docs_audit.py", "test_install_docs.py", "test_board_docs.py",
    "test_second_reviewer_docs.py", "test_skeleton_docs.py", "test_check_trust.py",
    "test_how_work_flows_docs.py", "test_factory_skill.py",
]


def manifest(root: Path, name: str = "sample") -> None:
    folder = root / "examples" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.yaml").write_text("name: x\n")


def backend(root: Path, name: str) -> None:
    (root / "backend").mkdir(parents=True, exist_ok=True)
    (root / "backend" / "pyproject.toml").write_text(f'[project]\nname = "{name}"\n')


def trees(tmp_path: Path) -> dict[str, Path]:
    """The starter, and projects made of it: with the example kept, without it, and odd ones."""
    found = {key: tmp_path / key for key in ("starter", "kept", "removed", "no_backend",
                                              "bad_toml")}
    backend(found["starter"], "backend")
    manifest(found["starter"])
    backend(found["kept"], "demo-backend")
    manifest(found["kept"])
    backend(found["removed"], "demo-backend")
    (found["removed"] / "examples" / "sample").mkdir(parents=True)
    manifest(found["no_backend"])
    (found["bad_toml"] / "backend").mkdir(parents=True)
    (found["bad_toml"] / "backend" / "pyproject.toml").write_text("name = = backend\n")
    return found


def test_is_starter_reads_the_backend_name(tmp_path):
    """The reset renames the backend to <name>-backend; it may keep the example (issue #314)."""
    found = trees(tmp_path)
    assert is_starter(found["starter"]) is True
    assert is_starter(found["kept"]) is False
    assert is_starter(found["removed"]) is False
    assert is_starter(found["no_backend"]) is False
    assert is_starter(found["bad_toml"]) is False


@pytest.mark.starter_only     # needs the starter's own tree; a project fails it
def test_the_starter_itself_is_the_starter():
    assert is_starter(ROOT) is True


def test_deploy_is_starter_matches(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "deploy_conftest", ROOT / "deploy" / "tests" / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for root in (*trees(tmp_path).values(), ROOT):
        assert module.is_starter(root) == is_starter(root), root


def project_copy(tmp_path: Path) -> Path:
    """The tracked and new files in a new repository, changed the way a project changes them."""
    top = tmp_path / "project"
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, check=True, capture_output=True).stdout.decode().split("\0")
    for name in filter(None, listed):
        source = ROOT / name
        if not source.exists() and not source.is_symlink():
            continue                                # tracked, but deleted in the working tree
        target = top / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
    pyproject = top / "backend" / "pyproject.toml"      # renamed; the example stays (#314)
    pyproject.write_text(pyproject.read_text().replace('name = "backend"', 'name = "my-backend"',
                                                       1))
    (top / "README.md").write_text("# My project\n")
    (top / "LICENSE").write_text("Mine.\n")
    service = top / "deploy" / "service.yaml"
    service.write_text(service.read_text().replace("@<owner>", "@someone"))
    config = top / ".factory" / "config.env"
    config.write_text(config.read_text().replace(
        "PRODUCT_PARTS=backend frontend deploy", "PRODUCT_PARTS=backend frontend"))
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.org"]
    for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                 [*identity, "commit", "-q", "-m", "project"]):
        subprocess.run(["git", *args], cwd=top, check=True, capture_output=True)
    return top


def test_the_marked_tests_skip_in_a_project_tree(tmp_path):
    top = project_copy(tmp_path)
    assert not is_starter(top)
    # The copy keeps the example module when this tree has it (#314); a project whose reset
    # deleted it has none, and the marked tests must skip there too.
    assert (bool(list((top / "examples").glob("*/manifest.yaml")))
            == bool(list((ROOT / "examples").glob("*/manifest.yaml"))))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTEST_"))}
    files = [f"factory/tests/{name}" for name in FACTORY_FILES]
    files.append("deploy/tests/test_service_yaml.py")
    # The environment of this run is already built: no second `uv run` to resolve and install.
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "-W", "error::pytest.PytestUnknownMarkWarning", *files],
                          cwd=top, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]
    assert " skipped" in done.stdout and " passed" in done.stdout, done.stdout[-500:]

