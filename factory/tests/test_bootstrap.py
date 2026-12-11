import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ("git", "make", "bash", "curl")


def run_with(tmp_path, available):
    """Run bootstrap.sh with a PATH that holds only `uname` and the named tools."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("uname", *available):
        (bin_dir / name).symlink_to(shutil.which(name))
    return subprocess.run(["/bin/sh", str(ROOT / "bootstrap.sh")],
                          env={"PATH": str(bin_dir)}, capture_output=True, text=True)


def test_passes_when_all_base_tools_exist(tmp_path):
    done = run_with(tmp_path, BASE)
    assert done.returncode == 0
    assert "Next: make setup" in done.stdout


def test_names_the_missing_tool_and_how_to_install_it(tmp_path):
    done = run_with(tmp_path, ("git", "bash", "curl"))
    assert done.returncode == 1
    assert "MISSING  make" in done.stdout
    assert "install with:" in done.stdout


def test_lists_every_missing_tool_not_only_the_first(tmp_path):
    done = run_with(tmp_path, ("bash",))
    assert done.returncode == 1
    for name in ("git", "make", "curl"):
        assert f"MISSING  {name}" in done.stdout
