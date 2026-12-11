"""A fresh project that has set up none of production still works (plan 8d, Review Focus 1).

On a copy of this tree: `new_project.py --no-check` makes the project, its backend tests pass,
and its backend, started with the values of .env.example and no deploy.env, makes data/app.db
and answers /health/ready with 200. The full `make test` and `make check` of a fresh project
are the drill's (plan 8d, Task 16), so that this test does not run itself again.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import IO

import pytest

import browser_ports

ROOT = Path(__file__).resolve().parents[2]
NAME = "demo-shop"
# The backend binds its port a moment after the choice; another gate may take it in between.
TRIES = 2


def run(command: list[str], cwd: Path, env: dict[str, str] | None = None,
        timeout: int = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                          timeout=timeout, check=False)


def clean_env() -> dict[str, str]:
    """The environment of the commands: none of the app's settings from outside, no git or
    make settings of the run that started the tests, no virtual environment of the factory."""
    drop = ("GIT_", "MAKE", "MFLAGS", "VIRTUAL_ENV", "UV_PROJECT", "PYTHON", "PYTEST")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    for name in ("APP_ENV", "LOG_LEVEL", "DATABASE_PATH", "RELEASE", "COOKIE_SECURE",
                 "API_URL", "NAME"):
        env.pop(name, None)
    return env


def copy_tree(target: Path) -> None:
    """The files git would hold (tracked, or new and not ignored), as they are on disk, in a
    new repository with one commit, so that new_project finds a clean tree."""
    listed = run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], ROOT,
                 clean_env())
    assert listed.returncode == 0, listed.stderr
    for name in sorted(set(filter(None, listed.stdout.split("\0")))):
        source = ROOT / name
        if source.is_file() and not source.is_symlink():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
    env = clean_env()
    for command in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "-c",
                     "core.hooksPath=/dev/null", "commit",
                     "-qm", "Start"]):
        done = run(command, target, env)
        assert done.returncode == 0, done.stderr
    # The frontend's installed packages, for `make api-client`. The link is kept out of git's
    # view so the tree stays clean (a .gitignore line `node_modules/` matches folders only).
    modules = ROOT / "frontend" / "node_modules"
    if modules.is_dir():
        (target / "frontend" / "node_modules").symlink_to(modules)
        with (target / ".git" / "info" / "exclude").open("a") as exclude:
            exclude.write("/frontend/node_modules\n")


def env_example(root: Path) -> dict[str, str]:
    """The settings .env.example gives a value. Its empty ones stay unset (their defaults)."""
    values = {}
    for line in (root / ".env.example").read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and not line.startswith("#") and value.strip():
            values[key.strip()] = value.strip()
    return values


def free_port() -> int:
    """A free port that the system picks (bind to port 0), never one of browser_ports.NEVER.
    Not a fixed start such as 8120: two gates at once would both take the same port (#283)."""
    while True:
        with socket.socket() as probe:
            probe.bind((browser_ports.HOST, 0))
            port = probe.getsockname()[1]
        if port not in browser_ports.NEVER:
            return port


def ready(port: int, deadline: float, server: subprocess.Popen[bytes],
          log: Path) -> tuple[int, dict]:
    last: Exception | None = None
    while time.monotonic() < deadline and server.poll() is None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health/ready",
                                        timeout=3) as answer:
                return answer.status, json.loads(answer.read())
        except OSError as error:
            last = error
            time.sleep(0.5)
    raise AssertionError(f"the backend did not answer: {last}\n{log.read_text()[-3000:]}")


def stop(server: subprocess.Popen[bytes]) -> None:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait()


def serve_and_ask(launch: Callable[[int, IO[str]], subprocess.Popen[bytes]], folder: Path,
                  choose: Callable[[], int] = free_port) -> tuple[int, int, dict]:
    """Starts the backend with `launch(port, log)` on a free port and asks /health/ready; it
    gives the port and the answer, and stops the backend. When the port was taken between the
    choice and the start ("address already in use"), it tries once more on another port."""
    for attempt in range(1, TRIES + 1):
        port = choose()
        path = folder / f"server-{attempt}.log"
        with path.open("w") as log:
            server = launch(port, log)
        try:
            return (port, *ready(port, time.monotonic() + 120, server, path))
        except AssertionError:
            if attempt == TRIES or "address already in use" not in path.read_text().lower():
                raise
        finally:
            stop(server)
    raise AssertionError("not reached")


@pytest.mark.starter_only     # needs the starter's own tree; a project fails it
def test_fresh_project_runs_without_production_settings(tmp_path):
    copy = tmp_path / "project"
    copy.mkdir()
    copy_tree(copy)
    env = clean_env()

    made = run([sys.executable, str(copy / "factory/scripts/new_project.py"), "--name", NAME,
                "--root", str(copy), "--no-check"], copy, env)
    assert made.returncode == 0, made.stdout[-3000:] + made.stderr[-3000:]
    assert f"service: {NAME}" in (copy / "deploy/service.yaml").read_text()

    # The deploy tests must also hold in a project: they once assumed the starter's own
    # service name and its one backend module (#248).
    deploy = run(["uv", "run", "--frozen", "--project", "backend", "pytest",
                  "deploy/tests/test_service_yaml.py", "deploy/tests/test_triage.py",
                  "-q", "-p", "no:cacheprovider"], copy, env)
    assert deploy.returncode == 0, deploy.stdout[-3000:] + deploy.stderr[-3000:]

    tests = run(["uv", "run", "--frozen", "--project", "backend", "pytest", "backend/tests",
                 "-q", "-p", "no:cacheprovider"], copy, env)
    assert tests.returncode == 0, tests.stdout[-3000:] + tests.stderr[-3000:]

    assert not (copy / "deploy.env").exists()
    assert not (copy / "data" / "app.db").exists()
    server_env = {**env, **env_example(copy)}

    def launch(port: int, log: IO[str]) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            ["uv", "run", "--frozen", "--project", "backend", "uvicorn", "app.main:app",
             "--app-dir", "backend/src", "--host", "127.0.0.1", "--port", str(port)],
            cwd=copy, env=server_env, stdout=log, stderr=subprocess.STDOUT)

    _, status, body = serve_and_ask(launch, tmp_path)
    assert status == 200, body
    assert body["status"] == "ok" and body["checks"] == {"database": "ok", "migrations": "ok"}
    assert (copy / "data" / "app.db").is_file()


# A stand-in backend: it listens on the port it is given and answers every GET with 200. When
# the port is taken it stops with Python's "Address already in use", as uvicorn does.
STAND_IN = """
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Answer(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"status": "ok"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Answer).serve_forever()
"""


def test_the_port_comes_from_the_system_and_is_not_a_fixed_one():
    # Two gates at once once both took 8120, the first free port from a fixed start (#283).
    ports = {free_port() for _ in range(5)}
    assert not ports & browser_ports.NEVER
    assert all(browser_ports.is_free(port) for port in ports)
    assert len(ports) > 1


def test_a_port_taken_between_the_choice_and_the_start_is_tried_once_more(tmp_path):
    # Another gate may take the chosen port before the backend binds it.
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        busy = taken.getsockname()[1]
        choices = iter([busy])
        tried = []

        def launch(port, log):
            tried.append(port)
            return subprocess.Popen([sys.executable, "-c", STAND_IN, str(port)], stdout=log,
                                    stderr=subprocess.STDOUT)

        port, status, body = serve_and_ask(launch, tmp_path,
                                           choose=lambda: next(choices, None) or free_port())
    assert tried[0] == busy and port == tried[1] != busy
    assert (status, body) == (200, {"status": "ok"})


def test_a_backend_that_stops_for_another_reason_is_not_started_again(tmp_path):
    tried = []

    def launch(port, log):
        tried.append(port)
        return subprocess.Popen([sys.executable, "-c", "raise SystemExit('no settings')"],
                                stdout=log, stderr=subprocess.STDOUT)

    with pytest.raises(AssertionError, match="no settings"):
        serve_and_ask(launch, tmp_path)
    assert len(tried) == 1
