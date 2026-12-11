"""The stop loop, for any AI tool that can be sent back to work when it wants to stop.

The rules (spec 02, section 10):
1. A clean working tree and the same commit as at session start: nothing to check.
2. Otherwise run the gate.
3. The gate fails: send the agent back with the reason, and count the round.
4. After LIMIT failed rounds: let it stop, and hand over to a person with a report.
5. Already sent back and the count is at the limit: let it stop. The loop can never run forever.
   The gate does not run again, but the stop is never silent: a person gets a message and a
   report. The loop itself ends the turn at the third failure, so it only gets here when
   something else wrote the counter.

The counter and the start record are files in .factory/log/. The guard blocks an agent's writes
there, but a script can still change them. Then: a forged counter ends in rule 5, and a forged
start record is believed (rule 1).

Next to them, the same folder keeps two files of the session for the event log: its run ID and
its number of prompts. A forged one only changes what the log says.
"""
from __future__ import annotations

import re
import secrets
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

LIMIT = 3


def safe_id(session_id: object) -> str:
    """A session ID as a safe part of a file name. The AI tool gives it; we do not trust it."""
    text = re.sub(r"[^A-Za-z0-9_-]", "_", str(session_id or ""))[:80]
    return text or "unknown"


Gate = Callable[[Path], tuple[int, str]]      # (exit code, the reason when it failed)


@dataclass(frozen=True)
class Decision:
    action: str      # allow: it may stop. continue: send it back. handover: a person takes over.
    reason: str      # for continue and handover; for allow only a notice the person should see
    round: int       # failed rounds so far in this loop


def _git(root: Path, *args: str) -> str | None:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def _log(root: Path, kind: str, session_id: object) -> Path:
    return root / ".factory" / "log" / f"{kind}-{safe_id(session_id)}"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def _write(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            path.unlink()      # never write through a link: it could point at any file
        path.write_text(text, encoding="utf-8")
    except OSError:
        pass       # decide() notices: it reads the count back


def record_start(root: Path, session_id: object) -> None:
    """Remember the commit the session started from. Called when a session starts or resumes."""
    path = _log(root, "session-start", session_id)
    if not path.exists():
        _write(path, (_git(root, "rev-parse", "HEAD") or "none") + "\n")


def start_commit(root: Path, session_id: object) -> str:
    """The commit the session started from, or "" when it is not known or there was none."""
    text = _read(_log(root, "session-start", session_id))
    return text if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", text) else ""


def read_run_id(root: Path, session_id: object) -> str | None:
    """The run of this session, as the start hook made it. None when there is none (yet)."""
    text = _read(_log(root, "run", session_id))
    return text if re.fullmatch(r"[0-9a-f]{12}", text) else None


def run_id(root: Path, session_id: object) -> str:
    """The run of this session: the one kept in .factory/log/run-<session>, or a new one.
    A session that is resumed keeps its run."""
    found = read_run_id(root, session_id)
    if found is None:
        found = secrets.token_hex(6)
        _write(_log(root, "run", session_id), found + "\n")
    return found


def count_prompt(root: Path, session_id: object) -> int:
    """Add one to the prompts of this session and give the new count. Only a count is kept."""
    count = read_prompts(root, session_id) + 1
    _write(_log(root, "prompts", session_id), f"{count}\n")
    return count


def read_prompts(root: Path, session_id: object) -> int:
    text = _read(_log(root, "prompts", session_id))
    return int(text) if text.isascii() and text.isdigit() else 0


def nothing_to_check(root: Path, session_id: object) -> bool:
    """Rule 1. When we do not know the start commit, the answer is no: run the gate."""
    start = _read(_log(root, "session-start", session_id))
    if not start:
        return False
    head = _git(root, "rev-parse", "HEAD") or "none"
    return head == start and _git(root, "status", "--porcelain") == ""


def read_count(root: Path, session_id: object) -> int:
    text = _read(_log(root, "stop-retries", session_id))
    return int(text) if text.isascii() and text.isdigit() else 0


def _handover(root: Path, session_id: object, reason: str) -> str:
    """Write the report for the person. The path, from the top of the repository."""
    name = f"stop-handover-{safe_id(session_id)}.md"
    _write(root / ".factory" / "reports" / name,
           f"# The agent stopped: the check failed {LIMIT} times in a row\n\n"
           "A person takes over from here. Run `make check` to see the failure again.\n\n"
           "The last failure:\n\n" + "".join(f"    {line}\n" for line in reason.splitlines()))
    return f".factory/reports/{name}"


def _at_the_limit(root: Path, session_id: object) -> str:
    """Rule 5. The message for the person; a report is written when there is none yet."""
    name = f"stop-handover-{safe_id(session_id)}.md"
    path = root / ".factory" / "reports" / name
    if not path.is_file() or path.is_symlink():
        _write(path, "# The agent stopped: the round counter was already at the limit\n\n"
               f"The counter said {LIMIT} failed rounds or more, so the check did not run on "
               "this stop. The work is not checked.\n\n"
               "There is no report of a third failure. The stop loop writes one before the "
               "counter gets this far, so something else changed the counter in "
               "`.factory/log/`.\n\n"
               "A person takes over from here. Run `make check`.\n")
    return (f"The round counter is at the limit of {LIMIT}, so the check did not run again and "
            f"the agent has stopped. The work is not checked. See .factory/reports/{name}. "
            "Run `make check`.")


def decide(root: Path, session_id: object, already_continuing: bool, gate: Gate) -> Decision:
    """What to do when the agent wants to stop. `already_continuing`: the AI tool says the
    agent is at work only because an earlier stop was refused."""
    if nothing_to_check(root, session_id):
        return Decision("allow", "", read_count(root, session_id))
    count = read_count(root, session_id)
    if count >= LIMIT:
        if already_continuing:
            return Decision("allow", _at_the_limit(root, session_id), count)
        count = 0          # a person gave a new instruction: a new loop
    code, reason = gate(root)
    counter = _log(root, "stop-retries", session_id)
    if code == 0:
        _write(counter, "0\n")
        return Decision("allow", "", 0)
    count += 1
    _write(counter, f"{count}\n")
    if read_count(root, session_id) != count:
        return Decision("allow", "The check failed, but the round counter cannot be written, so "
                        "the agent is not sent back. Run `make check` to see the failure.", count)
    if count >= LIMIT:
        report = _handover(root, session_id, reason)
        return Decision("handover", f"The check failed {LIMIT} times in a row, so the agent has "
                        f"stopped. A person takes over. The last failure is in {report}. "
                        "Run `make check` to see it again.", count)
    return Decision("continue", f"The check failed (round {count} of {LIMIT}). Fix the cause; "
                    "do not weaken the check. When you stop again, the check runs again.\n"
                    f"{reason}", count)
