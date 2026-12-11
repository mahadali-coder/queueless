"""Issue #388: the factory's own tests run in parallel only where the machine has spare cores."""
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import parallel_tests

FACTORY = Path(__file__).resolve().parents[1]


def workers(environ=None, cpus=32, load=0.0):
    return parallel_tests.workers({} if environ is None else environ, cpus, load)


def test_a_strong_idle_machine_runs_in_parallel_up_to_the_cap():
    assert workers(cpus=32) == parallel_tests.MAX_WORKERS
    assert workers(cpus=8) == 8


def test_below_four_spare_cores_it_runs_serially():
    assert workers(cpus=2) == 0
    assert workers(cpus=3) == 0
    assert workers(cpus=4) == 4


def test_a_busy_machine_counts_only_its_spare_cores():
    assert workers(cpus=32, load=26.4) == 5     # 5.6 spare cores, rounded down
    assert workers(cpus=32, load=29.0) == 0
    assert workers(cpus=32, load=20.0) == 12
    assert workers(cpus=8, load=5.0) == 0


def test_test_workers_forces_the_number():
    assert workers({"TEST_WORKERS": "1"}) == 0
    assert workers({"TEST_WORKERS": "0"}) == 0
    assert workers({"TEST_WORKERS": "6"}, cpus=2) == 6
    assert workers({"TEST_WORKERS": "auto"}, cpus=2) == 0
    assert workers({"TEST_WORKERS": ""}, cpus=32) == parallel_tests.MAX_WORKERS


def test_a_test_workers_that_is_no_number_stops_the_run():
    with pytest.raises(parallel_tests.WorkersError, match="TEST_WORKERS"):
        workers({"TEST_WORKERS": "many"})
    with pytest.raises(parallel_tests.WorkersError, match="TEST_WORKERS"):
        workers({"TEST_WORKERS": "-2"})


def test_inside_a_worker_a_nested_run_never_fans_out_again():
    assert workers({"PYTEST_XDIST_WORKER": "gw3"}) == 0
    assert workers({"PYTEST_XDIST_WORKER": "gw3", "TEST_WORKERS": "8"}) == 0


def test_the_lock_pins_the_plugin():
    # The lock, not pyproject.toml: in CI pyproject.toml is main's copy (GATE_FILES), and a
    # test must not depend on a gate file of the change (review C1).
    lock = tomllib.loads((FACTORY / "uv.lock").read_text(encoding="utf-8"))
    versions = {package["name"]: package["version"] for package in lock["package"]}
    assert versions["pytest-xdist"] == "3.8.0"


class Option:
    def __init__(self, **values):
        self.__dict__.update(values)


def test_xdist_is_switched_on_only_when_nothing_chose_already():
    option = Option(numprocesses=None, tx=[])
    parallel_tests.switch_on(option, has_xdist=True)
    assert option.numprocesses == "auto"
    for given in (0, 4):                         # -n0, -n 4
        option = Option(numprocesses=given, tx=[])
        parallel_tests.switch_on(option, has_xdist=True)
        assert option.numprocesses == given
    option = Option(numprocesses=None, tx=["popen"])     # --tx
    parallel_tests.switch_on(option, has_xdist=True)
    assert option.numprocesses is None
    option = Option()                            # -p no:xdist, or no xdist at all: no option
    parallel_tests.switch_on(option, has_xdist=False)
    assert not hasattr(option, "numprocesses")


def run_tiny(tmp_path, *args, workers="2"):
    """pytest on a tiny tree whose conftest switches xdist on as the factory's does."""
    tree = tmp_path / "tiny"
    tree.mkdir(exist_ok=True)
    (tree / "conftest.py").write_text(
        "import pytest\nimport parallel_tests\n\n"
        "@pytest.hookimpl(tryfirst=True)\ndef pytest_cmdline_main(config):\n"
        "    parallel_tests.switch_on(config.option, config.pluginmanager.hasplugin('xdist'))\n"
        "\n@pytest.hookimpl(optionalhook=True)\ndef pytest_xdist_auto_num_workers(config):\n"
        "    import os\n"
        "    return parallel_tests.workers(os.environ, parallel_tests.machine_cpus(), 0.0)\n")
    (tree / "test_one.py").write_text("def test_one():\n    assert True\n")
    env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
    env.update({"TEST_WORKERS": workers, "PYTHONPATH": str(FACTORY / "scripts")})
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
                          cwd=tree, env=env, capture_output=True, text=True, timeout=120)


def test_a_tree_runs_with_xdist_on_and_with_xdist_away(tmp_path):
    done = run_tiny(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 workers" in done.stdout
    done = run_tiny(tmp_path, "-p", "no:xdist")          # as where xdist is not installed
    assert done.returncode == 0, done.stdout + done.stderr
    assert "workers" not in done.stdout and "1 passed" in done.stdout
    done = run_tiny(tmp_path, workers="1")
    assert done.returncode == 0 and "workers" not in done.stdout


def test_a_nested_pytest_inherits_serial():
    # pytest_configure set it: the test's own environment is what a nested run starts from,
    # also after it drops every GIT_* and PYTEST_* name (review I4).
    assert os.environ["TEST_WORKERS"] == "0"
    kept = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTEST_"))}
    assert parallel_tests.workers(kept, 32, 0.0) == 0


def test_a_container_quota_caps_the_cpus(tmp_path):
    quota = tmp_path / "cpu.max"
    quota.write_text("200000 100000\n")
    assert parallel_tests.machine_cpus(quota) == min(2, parallel_tests.machine_cpus(
        tmp_path / "none"))
    assert parallel_tests.cgroup_cpus("max 100000") is None
    assert parallel_tests.cgroup_cpus("50000 100000") == 1
    assert parallel_tests.cgroup_cpus("junk") is None
