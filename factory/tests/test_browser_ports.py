"""The ports of the browser test: free ones when none is set, a plain line when a set one is busy.

Two gates on one machine (two worktrees, or two builds of luna-lite) must not share them.
"""
import socket
from pathlib import Path

import pytest

import browser_ports as bp
import check
import product_check as pc

GATE = Path("/gate")
FULL = {"PRODUCT_PARTS": "frontend"}
FRONTEND_FILES = ["frontend/package.json", "frontend/pnpm-lock.yaml", "frontend/tsconfig.json",
                  "frontend/tsconfig.check.json", "frontend/eslint.config.mjs"]


@pytest.fixture
def product_repo(tmp_path):
    (tmp_path / "frontend").mkdir()
    for name in FRONTEND_FILES:
        (tmp_path / name).write_text("")
    return tmp_path


def hold(port: int) -> socket.socket | None:
    """A listening socket on 127.0.0.1:port, or None when something else already holds it."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        return None
    sock.listen(1)
    return sock


def recorder():
    seen: list[str] = []

    def run(command, cwd):
        seen.append(command)
        return 0, ""
    return seen, run


def fail_if_called(command, cwd):
    raise AssertionError(f"nothing should run, but this did: {command}")


def test_with_8010_busy_the_browser_test_runs_on_other_free_ports(product_repo, tmp_path):
    held = hold(8010)              # None: something else holds it, which is just as busy
    try:
        seen, run = recorder()
        code, text = pc.run_step("test", product_repo, FULL, GATE, "", run, environ={},
                                 lock_dir=tmp_path / "locks")
    finally:
        if held:
            held.close()
    assert code == 0
    (browser,) = [c for c in seen if c.endswith("playwright test")]
    words = dict(word.split("=") for word in browser.split()[:2])
    api, web = int(words["API_PORT"]), int(words["WEB_PORT"])
    assert api != 8010 and api != web
    assert f"note: browser test ports: API {api}, web {web}" in text.splitlines()


def test_a_busy_fixed_port_fails_at_once_with_one_plain_line(product_repo, tmp_path):
    held = hold(0)
    assert held
    port = held.getsockname()[1]
    try:
        code, text = pc.run_step("test", product_repo, FULL, GATE, "", fail_if_called,
                                 environ={"API_PORT": str(port)}, lock_dir=tmp_path)
    finally:
        held.close()
    assert code == 2
    assert text == (f"browser test: port {port} (API_PORT) is in use. Free it, set API_PORT to "
                    "another port, or leave API_PORT unset to use a free one.")


def test_with_both_free_the_usual_ports_are_used(tmp_path):
    with bp.reserve({}, tmp_path, free=lambda port: True) as ports:
        assert (ports.api, ports.web) == (8010, 3010)
        assert ports.env() == "API_PORT=8010 WEB_PORT=3010"
        assert ports.line() == "note: browser test ports: API 8010, web 3010"


def test_set_ports_are_used_as_they_are(tmp_path):
    with bp.reserve({"API_PORT": "8123", "WEB_PORT": "3123"}, tmp_path,
                    free=lambda port: True) as ports:
        assert (ports.api, ports.web) == (8123, 3123)


def test_an_empty_setting_counts_as_unset(tmp_path):
    with bp.reserve({"API_PORT": "", "WEB_PORT": " "}, tmp_path, free=lambda p: True) as ports:
        assert (ports.api, ports.web) == (8010, 3010)


@pytest.mark.parametrize("value", ["abc", "0", "70000", "80;rm"])
def test_a_set_port_that_is_not_a_number_is_one_plain_line(tmp_path, value):
    with pytest.raises(bp.PortError) as error:
        bp.reserve({"WEB_PORT": value}, tmp_path, free=lambda port: True)
    assert str(error.value) == "browser test: WEB_PORT must be a port number, from 1 to 65535."


def test_a_port_that_another_gate_reserved_counts_as_busy(tmp_path):
    # The frontend takes its port only after its build, minutes later: the reservation (a
    # lock file) keeps a second gate off the port in the meantime.
    with bp.reserve({}, tmp_path, free=lambda port: True) as first:
        with bp.reserve({}, tmp_path, free=lambda port: True) as second:
            assert second.api != first.api and second.web != first.web
        with pytest.raises(bp.PortError, match="port 8010 .API_PORT. is in use"):
            bp.reserve({"API_PORT": "8010"}, tmp_path, free=lambda port: True)
    with bp.reserve({}, tmp_path, free=lambda port: True) as again:      # given back
        assert (again.api, again.web) == (8010, 3010)


def test_the_search_never_offers_the_ports_of_other_programs():
    # 8000 and 3000: make dev. 3001 and 4000: other programs of the machine. 4010: the gateway.
    for start in (2990, 3990, 4005, 7990):
        offered = list(bp.candidates(start))
        assert not set(offered) & NEVER_PORTS
        assert offered[0] == start
    for start in (3330, 9085, 9095):
        assert not set(bp.candidates(start)) & {3333, 9090, 9100}


NEVER_PORTS = {8000, 3000, 3001, 4000, 4010, 3333, 9090, 9100}


def test_the_never_list_has_the_common_dashboard_and_metrics_ports():
    assert bp.NEVER == NEVER_PORTS


@pytest.mark.parametrize("name", ["API_PORT", "WEB_PORT"])
@pytest.mark.parametrize("port", sorted(NEVER_PORTS))
def test_a_set_port_in_the_never_list_is_refused_with_one_plain_line(tmp_path, name, port):
    taken = []
    with pytest.raises(bp.PortError) as error:
        bp.reserve({name: str(port)}, tmp_path, free=lambda p: taken.append(p) or True)
    assert str(error.value) == (f"browser test: port {port} ({name}) is not allowed: it is a "
                                f"common port for other programs. Set {name} to another port, "
                                f"or leave {name} unset to use a free one.")
    assert port not in taken            # refused before any check of the port


def test_a_refused_set_port_keeps_no_reservation(tmp_path):
    with pytest.raises(bp.PortError):
        bp.reserve({"API_PORT": "8123", "WEB_PORT": "3333"}, tmp_path, free=lambda p: True)
    with bp.reserve({"API_PORT": "8123"}, tmp_path, free=lambda p: True) as ports:
        assert ports.api == 8123


def test_the_two_ports_are_never_the_same(tmp_path):
    with bp.reserve({"API_PORT": "3010"}, tmp_path, free=lambda port: True) as ports:
        assert ports.api == 3010 and ports.web != 3010


def test_the_gate_shows_the_note_lines_of_a_passing_step(repo):
    config = {"TEST_CMD": "echo 'some output'; echo 'note: browser test ports: x' >&2"}
    result = check.run_configured("test", config, ("test",), repo)
    assert result.result == "pass"
    assert result.detail == "note: browser test ports: x"


def test_the_playwright_settings_read_the_ports_of_the_gate():
    text = (Path(pc.__file__).parents[2] / "frontend" / "playwright.config.ts").read_text()
    assert "process.env.API_PORT" in text and "process.env.WEB_PORT" in text
    assert "--port ${backendPort}" in text and "--port ${frontendPort}" in text


def test_a_lock_file_that_cannot_be_opened_is_one_plain_line(product_repo, tmp_path,
                                                             monkeypatch):
    # Another user of the machine may own the lock file in the shared temp folder. The refusal
    # is made up here, because root (CI runs in a container as root) can open any file.
    locks = tmp_path / "locks"

    def refused(path, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(bp, "open", refused, raising=False)
    code, text = pc.run_step("test", product_repo, FULL, GATE, "", fail_if_called,
                             environ={}, lock_dir=locks)
    assert code == 2
    assert text == (f"browser test: cannot open the lock file {locks / '8010.lock'} "
                    "(Permission denied). Remove it, or give this user access to it.")
