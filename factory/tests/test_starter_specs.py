"""The starter's own specs (issue #347): every acceptance point of `docs/specs/` is tied to a
test, with SPEC_RULES on, before and after the example module is removed."""
import shutil
import subprocess
from pathlib import Path

import pytest

import manifest as mf
import new_project as np
import remove_example as rx
import spec_rules
from setup_fakes import Calls, git
from spec_format import load_specs

ROOT = Path(__file__).resolve().parents[2]
ON = {"SPEC_RULES": "on", "SPEC_DIR": "docs/specs"}
SKELETON = {"docs/specs/errors.md", "docs/specs/health.md", "docs/specs/ops.md",
            "docs/specs/platform.md", "docs/specs/telemetry.md", "docs/specs/web.md"}


def spec_paths(root: Path) -> set[str]:
    return {spec.path for spec in load_specs(root, "docs/specs")}


def starter_files() -> list[str]:
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--cached", "--others",
                             "--exclude-standard"], capture_output=True, text=True,
                            check=True).stdout.splitlines()
    return [name for name in listed if (ROOT / name).is_file() and not (ROOT / name).is_symlink()]


@pytest.fixture
def starter_copy(tmp_path):
    """The files of this checkout, as they are on disk, in a new repository with one commit."""
    copy = tmp_path / "starter"
    for name in starter_files():
        (copy / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, copy / name)
    subprocess.run(["git", "init", "-q", "-b", "main", str(copy)], check=True)
    git(copy, "add", "-A")
    git(copy, "commit", "-qm", "copy")
    return copy


@pytest.mark.starter_only
def test_the_starter_has_a_spec_for_each_part_of_the_skeleton_and_the_example():
    examples = {np.spec_file(found.name) for found in mf.load_all(ROOT)}
    assert examples and spec_paths(ROOT) == SKELETON | examples
    assert not (ROOT / "docs/specs/factory-setup.md").exists()
    assert (ROOT / "docs/designs/factory-setup.md").is_file()


@pytest.mark.starter_only
def test_the_gate_step_passes_on_the_starter_with_spec_rules_on():
    result = spec_rules.ids_step(ROOT, ON)
    assert (result.result, result.detail) == ("pass", "")


@pytest.mark.starter_only
def test_after_remove_example_the_gate_step_still_passes(starter_copy):
    assert mf.load_all(starter_copy)
    assert rx.run(starter_copy, call=Calls()) == 0
    git(starter_copy, "add", "-A")
    result = spec_rules.ids_step(starter_copy, ON)
    assert (result.result, result.detail) == ("pass", "")
    assert spec_paths(starter_copy) == SKELETON
