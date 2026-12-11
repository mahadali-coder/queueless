"""Issue #421: the type check runs on a person's Mac too, so the code must type-check as macOS.

pyright checks for the platform it runs on. CI runs on Linux, so a Linux-only call such as
os.sched_getaffinity passed there and stopped the first push of a set-up on a Mac. This test
type-checks the factory and deploy code as macOS on every run, on any machine.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PYRIGHT = Path(sys.executable).parent / "pyright"


@pytest.mark.parametrize("target", [[], ["deploy"]], ids=["factory", "deploy"])
def test_the_python_code_type_checks_as_macos(target):
    if not PYRIGHT.exists():
        pytest.skip("pyright is not installed here")
    if target and not (ROOT / target[0]).is_dir():
        pytest.skip(f"no {target[0]}/ here")
    done = subprocess.run([str(PYRIGHT), "-p", "factory/pyproject.toml", "--pythonplatform",
                           "Darwin", *target], cwd=ROOT, capture_output=True, text=True,
                          check=False, timeout=600)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
