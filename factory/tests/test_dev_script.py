import os
import pty
import random
import select
import signal
import socket
import subprocess
import time
from pathlib import Path

from make_helpers import makefile_text

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "factory" / "scripts" / "dev.sh"
# The test programs sleep for a length no other run has: this run's process number and a random
# part. A fixed length made a second run of this file (or any stray `sleep` of that length) fail it.
SLEEP_MARKER = f"{os.getpid()}{random.randrange(1000, 10000)}"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def dev_env(backend, frontend):
    # Free ports from the system: dev.sh stops when a port is taken, and the usual ones may be.
    return {**os.environ, "DEV_BACKEND_CMD": backend, "DEV_FRONTEND_CMD": frontend,
            "API_PORT": str(free_port()), "WEB_PORT": str(free_port())}


def start(tmp_path, backend, frontend):
    env = dev_env(backend, frontend)
    return subprocess.Popen(["/bin/bash", str(SCRIPT)], env=env, cwd=tmp_path,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def sleepers_left():
    found = subprocess.run(["pgrep", "-f", f"^sleep {SLEEP_MARKER}$"], capture_output=True)
    return found.returncode == 0


def wait_for(path, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return path.read_text().strip()
        time.sleep(0.05)
    raise AssertionError(f"{path} was not written")


def sleeper(note: Path) -> str:
    # A program that writes its own process number, starts a child, and waits.
    return f'echo $$ > "{note}"; sleep {SLEEP_MARKER} & wait'


def test_ctrl_c_stops_both_programs_and_their_children(tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    dev = start(tmp_path, sleeper(one), sleeper(two))
    pids = [int(wait_for(one)), int(wait_for(two))]
    dev.send_signal(signal.SIGINT)
    assert dev.wait(timeout=10) == 0
    time.sleep(0.3)
    assert not any(alive(pid) for pid in pids)
    assert not sleepers_left()


def test_a_program_that_fails_to_start_ends_the_whole_run_with_a_failure(tmp_path):
    other = tmp_path / "other"
    # The failing program waits until the other one has written its number: without that the
    # other one can be stopped before its first line, and there is no number to look at.
    failing = f'until [ -s "{other}" ]; do sleep 0.05; done; echo cannot start API_URL >&2; exit 3'
    dev = start(tmp_path, failing, sleeper(other))
    out, _ = dev.communicate(timeout=15)
    assert dev.returncode == 1
    assert "API_URL" in out
    assert not alive(int(wait_for(other)))


def test_the_real_backend_command_hides_the_address_of_a_request():
    text = SCRIPT.read_text()
    assert "--no-access-log" in text
    assert '--port "$API_PORT"' in text and '--port "$WEB_PORT"' in text
    assert 'API_PORT="${API_PORT:-8000}"' in text and 'WEB_PORT="${WEB_PORT:-3000}"' in text


def test_make_dev_runs_the_script():
    assert "\ndev:\n\t@factory/scripts/dev.sh\n" in makefile_text()


def run_on_terminal(tmp_path, backend, frontend, keys=b"", wait_for_notes=()):
    """Runs dev.sh with a real terminal. Returns its exit status and what it printed."""
    env = dev_env(backend, frontend)
    pid, master = pty.fork()
    if pid == 0:
        os.chdir(tmp_path)
        os.execve("/bin/bash", ["bash", str(SCRIPT)], env)
    for note in wait_for_notes:
        wait_for(note)
    if keys:
        os.write(master, keys)
    output = b""
    deadline = time.monotonic() + 15
    done = None
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                chunk = b""
            output += chunk
        finished, status = os.waitpid(pid, os.WNOHANG)
        if finished:
            done = os.waitstatus_to_exitcode(status)
            break
    if done is None:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    os.close(master)
    return done, output.decode(errors="replace")


def test_a_program_that_reads_the_terminal_gets_end_of_file_and_does_not_hang(tmp_path):
    status, out = run_on_terminal(tmp_path, "read line; echo got-eof >&2; exit 4",
                                  "read line; exit 5")
    assert status == 1, f"dev.sh did not end: {out}"
    assert "got-eof" in out


def test_ctrl_c_on_a_terminal_stops_both_programs_and_ends_with_0(tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    status, _ = run_on_terminal(tmp_path, sleeper(one), sleeper(two), keys=b"\x03",
                                wait_for_notes=(one, two))
    assert status == 0
    time.sleep(0.3)
    assert not alive(int(one.read_text())) and not alive(int(two.read_text()))
    assert not sleepers_left()


def test_the_frontend_listens_on_this_machine_only_as_the_backend_does():
    # `next dev` with no --hostname listens on every network of the machine.
    text = SCRIPT.read_text()
    (frontend,) = [line for line in text.splitlines() if line.startswith("frontend=")]
    assert 'next dev --hostname 127.0.0.1 --port "$WEB_PORT"' in frontend
    (backend,) = [line for line in text.splitlines() if line.startswith("backend=")]
    assert "--host" not in backend            # uvicorn's own default is 127.0.0.1
    package = (ROOT / "frontend" / "package.json").read_text()
    assert '"dev": "next dev --hostname 127.0.0.1 --port 3000"' in package
