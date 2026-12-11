"""`make dev` (factory/scripts/dev.sh): API_PORT and WEB_PORT, a clear stop when a port is
taken, and the values of .env (issue #258). The ports come from the system: never a fixed one."""
import os
import socket
import subprocess
from pathlib import Path

import install_tools

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "factory" / "scripts" / "dev.sh"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def run_dev(tmp_path, backend="true", frontend="sleep 5", **values):
    """Runs dev.sh in tmp_path (its top folder) and waits for it. The backend ends first (after
    it has written what it saw), and dev.sh then stops the frontend."""
    env = {key: value for key, value in os.environ.items()
           if key not in ("API_PORT", "WEB_PORT", "API_URL")}
    env.update(values, DEV_BACKEND_CMD=backend, DEV_FRONTEND_CMD=frontend)
    return subprocess.run(["/bin/bash", str(SCRIPT)], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=20)


def test_a_taken_api_port_stops_before_anything_starts(tmp_path):
    started = tmp_path / "started"
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        done = run_dev(tmp_path, backend=f'touch "{started}"', frontend=f'touch "{started}"',
                       API_PORT=str(port), WEB_PORT=str(free_port()))
    assert done.returncode != 0
    lines = done.stderr.strip().splitlines()
    assert len(lines) == 1, done.stderr
    assert f"port {port} is taken" in lines[0] and "make dev API_PORT=<port>" in lines[0]
    assert not started.exists()


def test_a_taken_web_port_names_web_port(tmp_path):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        done = run_dev(tmp_path, API_PORT=str(free_port()), WEB_PORT=str(port))
    assert done.returncode != 0
    assert f"port {port} is taken" in done.stderr and "make dev WEB_PORT=<port>" in done.stderr


def test_a_port_that_is_not_a_number_is_refused(tmp_path):
    done = run_dev(tmp_path, API_PORT="80a", WEB_PORT=str(free_port()))
    assert done.returncode != 0 and "API_PORT" in done.stderr


def test_the_web_proxy_follows_api_port(tmp_path):
    seen = tmp_path / "seen"
    api, web = free_port(), free_port()
    run_dev(tmp_path, backend=f'echo "$API_PORT $WEB_PORT $API_URL" > "{seen}"',
            API_PORT=str(api), WEB_PORT=str(web), API_URL="http://127.0.0.1:1")
    assert seen.read_text().split() == [str(api), str(web), f"http://127.0.0.1:{api}"]


def example(tmp_path, *keys):
    (tmp_path / ".env.example").write_text("# names only\n" + "".join(f"{k}=\n" for k in keys),
                                           encoding="utf-8")


def test_dot_env_is_read_and_the_environment_wins(tmp_path):
    seen, planted = tmp_path / "seen", tmp_path / "planted"
    example(tmp_path, "DEV_FROM_FILE", "DEV_BOTH", "DEV_CODE", "DEV_EMPTY")
    (tmp_path / ".env").write_text(
        "# a comment\n"
        "\n"
        "DEV_FROM_FILE=from file\n"
        "DEV_BOTH=from file\n"
        f"DEV_CODE=$(touch {planted})\n"
        "DEV_EMPTY=\n"
        "  # an indented comment\n"
        f"API_PORT={free_port()}\n", encoding="utf-8")
    show = ('printf "%s|%s|%s|%s|%s\\n" "$DEV_FROM_FILE" "$DEV_BOTH" "$DEV_CODE" '
            '"${DEV_EMPTY-unset}" "$API_PORT"')
    done = run_dev(tmp_path, backend=f'{show} > "{seen}"', DEV_BOTH="from shell",
                   WEB_PORT=str(free_port()))
    assert done.returncode in (0, 1), done.stderr
    file_port = (tmp_path / ".env").read_text().splitlines()[-1].split("=")[1]
    assert seen.read_text().strip().split("|") == [
        "from file", "from shell", f"$(touch {planted})", "unset", file_port]
    assert not planted.exists()


def test_a_line_that_is_not_key_value_is_named_and_skipped(tmp_path):
    seen = tmp_path / "seen"
    example(tmp_path, "DEV_X", "DEV_Y")
    (tmp_path / ".env").write_text("export DEV_X=1\nDEV_Y=2\n", encoding="utf-8")
    done = run_dev(tmp_path, backend=f'echo "${{DEV_X-unset}} $DEV_Y" > "{seen}"',
                   API_PORT=str(free_port()), WEB_PORT=str(free_port()))
    assert ".env line 1" in done.stderr
    assert seen.read_text().split() == ["unset", "2"]


def test_no_dot_env_is_fine(tmp_path):
    done = run_dev(tmp_path, API_PORT=str(free_port()), WEB_PORT=str(free_port()))
    assert ".env" not in done.stderr


def test_only_the_keys_of_the_example_and_the_ports_are_taken(tmp_path):
    """A key that is not a setting of the app (BASH_ENV, DEV_BACKEND_CMD, PATH, ...) could run
    code; it is skipped with one line that names it."""
    seen, hooked = tmp_path / "seen", tmp_path / "hooked"
    hook = tmp_path / "hook.sh"
    hook.write_text(f'touch "{hooked}"\n', encoding="utf-8")
    example(tmp_path, "DEV_OK")
    (tmp_path / ".env").write_text(
        f"BASH_ENV={hook}\n"
        f"DEV_BACKEND_CMD=touch {hooked}\n"
        "DEV_OK=yes\n"
        f"WEB_PORT={free_port()}\n", encoding="utf-8")
    env_api = str(free_port())
    done = run_dev(tmp_path, backend=f'echo "$DEV_OK ${{BASH_ENV-unset}}" > "{seen}"',
                   API_PORT=env_api)
    assert seen.read_text().split() == ["yes", "unset"]
    assert not hooked.exists()
    assert "BASH_ENV" in done.stderr and "DEV_BACKEND_CMD" in done.stderr


def test_an_indented_line_is_read_like_an_indented_comment(tmp_path):
    seen = tmp_path / "seen"
    example(tmp_path, "DEV_IN")
    (tmp_path / ".env").write_text("   DEV_IN=yes\n", encoding="utf-8")
    done = run_dev(tmp_path, backend=f'echo "$DEV_IN" > "{seen}"',
                   API_PORT=str(free_port()), WEB_PORT=str(free_port()))
    assert seen.read_text().strip() == "yes", done.stderr


def test_a_fresh_env_file_leaves_telemetry_off_in_make_dev(tmp_path):
    """The installer's .env, made from the real .env.example, read by dev.sh."""
    (tmp_path / ".env.example").write_text((ROOT / ".env.example").read_text(encoding="utf-8"),
                                           encoding="utf-8")
    assert install_tools.ensure_env_file(tmp_path)
    seen = tmp_path / "seen"
    env_free = {"API_PORT": str(free_port()), "WEB_PORT": str(free_port())}
    show = 'echo "[${OTEL_EXPORTER_OTLP_ENDPOINT-}]"'
    done = run_dev(tmp_path, backend=f'{show} > "{seen}"', **env_free)
    assert seen.read_text().strip() == "[]", done.stderr


def test_equal_ports_are_refused_before_any_port_is_tried(tmp_path):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = str(taken.getsockname()[1])
        done = run_dev(tmp_path, API_PORT=port, WEB_PORT=port)
    assert done.returncode != 0
    assert "both" in done.stderr and "taken" not in done.stderr


def test_the_port_check_also_asks_ipv6():
    assert "/dev/tcp/::1/" in SCRIPT.read_text()
