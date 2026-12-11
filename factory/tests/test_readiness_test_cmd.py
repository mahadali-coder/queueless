"""`make readiness` in a project that `factory/install` set up (issue #82).

Such a project has no product check and no `test:` target: the installed Makefile only
includes factory/factory.mk. Its tests are TEST_CMD in .factory/config.env, the command the
gate's test step runs. Readiness runs that command when PRODUCT_PARTS is empty. Each test builds
a small repository with real git in `tmp_path`; `gh` is replaced, the test command is real."""
import subprocess
from pathlib import Path

import pytest

import readiness as rd
from readiness import Tools


def make_installed(tmp_path: Path, config: str, name: str = "repo") -> Path:
    """A repository laid out like one the installer set up, with this config.env."""
    root = tmp_path / name
    files = {"Makefile": "include factory/factory.mk\n", "tests/test_a.py": "x\n",
             ".factory/config.env": config, "README.md": "# x\n"}
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "first"]):
        subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                        *args], capture_output=True, check=True)
    return root


def found(repo: Path, run_tests: bool = True) -> dict[str, rd.Check]:
    """The two test checks, with the real test run and no gh."""
    base = Tools(gh=lambda args: None, run_tests=rd.real_run_tests)
    checks = rd.checks(repo, rd.tools_for(repo, run_tests, base))
    return {c.name: c for c in checks if c.name in ("Tests pass", "Unit tests within the limit")}


def test_the_test_cmd_of_an_installed_project_runs_and_passes(tmp_path):
    repo = make_installed(tmp_path, "PRODUCT_PARTS=\nUNIT_TEST_LIMIT_SECONDS=60\n"
                                    "TEST_CMD=echo ran >> ran.txt\n")
    got = found(repo)
    assert got["Tests pass"].result == "pass", got
    assert got["Unit tests within the limit"].result == "pass", got
    assert (repo / "ran.txt").read_text() == "ran\n"      # once, for both checks


def test_the_test_cmd_is_read_as_the_gate_reads_it_and_run_by_a_shell(tmp_path):
    # Quotes around the whole value go, as in the gate; && and > need a shell, as in the gate.
    repo = make_installed(tmp_path, "PRODUCT_PARTS=\n"
                                    "TEST_CMD=\"true && echo ok > ran.txt\"\n")
    code, seconds = rd.real_run_tests(repo)  # type: ignore[misc]
    assert code == 0 and seconds >= 0 and (repo / "ran.txt").read_text() == "ok\n"


def test_a_failing_test_cmd_fails_and_names_the_setting(tmp_path):
    repo = make_installed(tmp_path, "PRODUCT_PARTS=\nTEST_CMD=exit 3\n")
    got = found(repo)["Tests pass"]
    assert got.result == "fail", got
    assert "TEST_CMD" in got.reason and "exit code 3" in got.reason


def test_a_test_cmd_that_cannot_start_is_unknown(tmp_path):
    repo = make_installed(tmp_path, "PRODUCT_PARTS=\nTEST_CMD=no-such-program-82\n")
    got = found(repo)["Tests pass"]
    assert got.result == "unknown" and "127" in got.reason, got


@pytest.mark.parametrize("config", ["PRODUCT_PARTS=\nUNIT_TEST_LIMIT_SECONDS=60\nTEST_CMD=\n",
                                    "PRODUCT_PARTS=\nUNIT_TEST_LIMIT_SECONDS=60\n"])
def test_an_empty_test_cmd_is_unknown_with_its_own_reason(tmp_path, config):
    repo = make_installed(tmp_path, config)
    assert rd.real_run_tests(repo) is None
    for check in found(repo).values():
        assert check.result == "unknown", check
        assert "TEST_CMD in .factory/config.env is empty" in check.reason


def test_another_installed_project_runs_nothing_without_run_tests(tmp_path):
    repo = make_installed(tmp_path, "PRODUCT_PARTS=\nTEST_CMD=echo ran > ran.txt\n")
    for check in found(repo, run_tests=False).values():
        assert check.result == "unknown" and check.reason == rd.NOT_RUN
    assert not (repo / "ran.txt").exists()


def test_with_parts_the_test_cmd_is_not_the_test_command(tmp_path):
    # PRODUCT_PARTS names a part: the tests are `make test` of the product check, not TEST_CMD.
    repo = make_installed(tmp_path, "PRODUCT_PARTS=backend\nTEST_CMD=echo ran > ran.txt\n")
    assert rd.real_run_tests(repo) is None
    got = found(repo)["Tests pass"]
    assert got.result == "unknown" and "no known test command" in got.reason
    assert not (repo / "ran.txt").exists()


def test_without_a_settings_file_there_is_no_known_test_command(tmp_path):
    repo = make_installed(tmp_path, "")
    (repo / ".factory/config.env").unlink()
    assert rd.real_run_tests(repo) is None
    assert "no known test command" in found(repo)["Tests pass"].reason


def test_the_starter_layout_still_runs_make_test_before_the_test_cmd(tmp_path):
    repo = make_installed(tmp_path, "PRODUCT_PARTS=\nTEST_CMD=echo cmd > ran.txt\n")
    (repo / "Makefile").write_text("test:\n\t@echo make > ran.txt\n", encoding="utf-8")
    (repo / "factory/scripts").mkdir(parents=True)
    (repo / "factory/scripts/product_check.py").write_text("x\n", encoding="utf-8")
    assert rd.real_run_tests(repo)[0] == 0  # type: ignore[index]
    assert (repo / "ran.txt").read_text() == "make\n"
