import json
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

import cross_check
import events
import gate_helpers
import validate
from checker_output import CheckerResult
from gate_helpers import git


def test_an_event_has_the_common_fields_and_says_what_is_not_known(tmp_path):
    events.write_event(tmp_path, "validate_result", {"gate": "pass"}, {"FACTORY_TASK_ID": "42"})
    line = (tmp_path / ".factory" / "log" / "events.jsonl").read_text().splitlines()[0]
    event = json.loads(line)
    assert event["event"] == "validate_result"
    assert event["task_id"] == "42"
    assert event["run_id"] is None
    assert "run_id" in event["reason"] and "task_id" not in event["reason"]
    assert event["ts"].endswith("Z")
    assert event["data"] == {"gate": "pass"}


def test_a_log_that_cannot_be_written_is_not_an_error(tmp_path):
    (tmp_path / ".factory").write_text("a file where a folder should be")
    events.write_event(tmp_path, "validate_result", {}, {})


# --- the format ---------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "factory" / "scripts"
KNOWN = {"ts": "2026-10-14T10:00:00Z", "task_id": "7", "run_id": "r1", "session_id": "s1",
         "actor": "person"}
WHOLE_ENVIRON = {"FACTORY_TASK_ID": "7", "FACTORY_RUN_ID": "r1", "FACTORY_SESSION_ID": "s1",
                 "FACTORY_ACTOR": "person"}


def line(kind="check_step", data=None, **changes):
    made = {**KNOWN, "event": kind,
            "data": {"mode": "full", "step": "lint", "result": "pass", "duration_ms": 4}
            if data is None else data}
    made.update(changes)
    return made


def log_of(root):
    return root / ".factory" / "log" / "events.jsonl"


def test_there_are_fifteen_kinds_and_seven_common_fields():
    assert set(events.KINDS) == {
        "run_started", "run_finished", "check_step", "validate_result", "cross_check_result",
        "model_usage", "route_decision", "human_interaction", "pr_opened", "pr_first_review",
        "pr_merged", "deployed", "incident_linked", "reverted", "budget_refused"}
    assert events.COMMON == ("ts", "event", "task_id", "run_id", "session_id", "actor", "data")
    assert set(events.KINDS["check_step"]) == {"mode", "step", "result", "duration_ms", "gate_id",
                                               "stage", "cpu_ms"}
    assert events.KINDS["validate_result"]["checkers"] == "counts"


def test_every_line_the_gate_and_the_checkers_write_today_is_good(capsys, repo, tmp_path):
    gate_helpers.run(capsys, repo, gate_helpers.settings(tmp_path), "--full")
    git(repo, "checkout", "-q", "-b", "feature/login")
    (repo / "a.txt").write_text("changed\n")
    config = {"BASE_REF": "main", "SPEC_DIR": "docs/specs"}
    validate.prepare(repo, config, "t1", None, "", lambda root: (2, "broken"), {})
    validate.prepare(repo, config, "t1", None, "", lambda root: (0, ""), {})
    validate.report(repo, "t1", {"FACTORY_TASK_ID": "42"})
    result = CheckerResult("spec", "WARN", (), 1, "", True)
    cross_check.write_event(repo, "change", "codex", result, 2, {})
    found, skipped = events.read_events(log_of(repo))
    assert skipped == 0
    assert {item["event"] for item in found} == {
        "check_step", "validate_result", "cross_check_result"}
    assert len(found) >= 7
    for item in found:
        assert events.problems(item) == [], item


@pytest.mark.parametrize("made, word", [
    (line("no_such_kind"), "event"),
    (line(data={"mode": "full", "colour": "red"}), "colour"),
    (line(data={"step": 5}), "step"),
    (line(data={"duration_ms": "fast"}), "duration_ms"),
    (line(data={"duration_ms": True}), "duration_ms"),
    (line("validate_result", {"spec_found": "yes"}), "spec_found"),
    (line("validate_result", {"checkers": "none"}), "checkers"),
    (line(data={"step": "x" * 201}), "step"),
    (line(task_id=None), "task_id"),
    (line(actor=None), "actor"),
    (line(data={"step": None}), "step"),
    (line(task_id=None, reason=""), "reason"),
    (line(reason=7), "reason"),
    (line(data=[1]), "data"),
    ({k: v for k, v in line().items() if k != "ts"}, "ts"),
])
def test_a_line_that_breaks_the_format_gets_one_sentence_that_names_the_field(made, word):
    found = events.problems(made)
    assert len(found) == 1
    assert word in found[0]


def test_a_good_line_has_no_problem_and_a_null_with_a_reason_is_good():
    assert events.problems(line()) == []
    assert events.problems(line(task_id=None, reason="not set by the caller: task_id")) == []
    assert events.problems(line(data={"step": None}, reason="not known")) == []


def test_a_label_of_200_characters_is_good_and_secret_looking_text_is_not_judged_here():
    assert events.problems(line(data={"step": "x" * 200})) == []
    assert events.problems(line(data={"step": "AKIA" + "Q7ZT4M2XP5LK" + "WB3N"})) == []


def test_counts_hold_numbers_flags_labels_and_null_at_any_depth():
    deep = {"spec": {"verdict": "PASS", "high": 0, "valid": True, "tries": None}}
    assert events.problems(line("validate_result", {"checkers": deep})) == []
    assert events.problems(line("validate_result", {"checkers": {"spec": [1]}})) != []


def test_a_none_value_without_a_reason_is_written_with_one_and_does_not_raise(tmp_path):
    events.write_event(tmp_path, "check_step", {"step": None, "mode": None}, WHOLE_ENVIRON)
    written = json.loads(log_of(tmp_path).read_text())
    assert written["reason"] == "not given by the writer: step, mode"
    assert events.problems(written) == []


def test_a_reason_from_the_writer_is_kept_and_joins_the_unset_ids(tmp_path):
    events.write_event(tmp_path, "check_step", {"step": None}, WHOLE_ENVIRON,
                       reason="the tool gave no step")
    assert json.loads(log_of(tmp_path).read_text())["reason"] == "the tool gave no step"
    events.write_event(tmp_path, "check_step", {"step": None}, {}, reason="no step known")
    last = json.loads(log_of(tmp_path).read_text().splitlines()[-1])
    assert "task_id" in last["reason"] and "no step known" in last["reason"]


def test_a_reason_given_with_no_null_is_left_out(tmp_path):
    events.write_event(tmp_path, "check_step", {"step": "lint"}, WHOLE_ENVIRON, reason="spare")
    assert "reason" not in json.loads(log_of(tmp_path).read_text())


WRITER = """
import sys
sys.path.insert(0, sys.argv[1])
import events
from pathlib import Path
for number in range(200):
    events.write_event(Path(sys.argv[2]), "check_step",
                       {"mode": "full", "step": "s" * 150, "result": "pass",
                        "duration_ms": number}, {"FACTORY_TASK_ID": sys.argv[3]})
"""


def test_eight_processes_write_to_one_log_and_no_line_is_torn(tmp_path):
    workers = [subprocess.Popen([sys.executable, "-c", WRITER, str(SCRIPTS), str(tmp_path),
                                 str(number)]) for number in range(8)]
    assert [worker.wait() for worker in workers] == [0] * 8
    found, skipped = events.read_events(log_of(tmp_path))
    assert (len(found), skipped) == (1600, 0)
    assert all(len(json.dumps(item)) > 300 for item in found)


def test_a_log_with_damage_gives_the_good_lines_and_counts_the_rest(tmp_path):
    good = json.dumps(line()).encode()
    path = log_of(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\n".join([good, b'{"ts": "2026-10', b"not json", b"\xff\xfe",
                                 b"[1, 2]", good]) + b"\n")
    found, skipped = events.read_events(path)
    assert (len(found), skipped) == (2, 4)


def test_a_missing_log_is_no_events_and_none_skipped(tmp_path):
    assert events.read_events(tmp_path / "nothing.jsonl") == ([], 0)


def test_the_task_is_the_given_one_else_the_branch_and_not_main(repo):
    assert events.ids(repo, {}) == {}
    assert events.ids(repo, {"FACTORY_TASK_ID": "42", "FACTORY_RUN_ID": "r", "FACTORY_SESSION_ID":
                             "s"}) == {"FACTORY_TASK_ID": "42", "FACTORY_RUN_ID": "r",
                                       "FACTORY_SESSION_ID": "s"}
    git(repo, "checkout", "-q", "-b", "feature/login")
    assert events.ids(repo, {}) == {"FACTORY_TASK_ID": "feature-login"}
    assert events.ids(repo, {"FACTORY_TASK_ID": "42"}) == {"FACTORY_TASK_ID": "42"}


def test_a_folder_that_is_no_repository_gives_no_task_and_no_error(tmp_path):
    assert events.ids(tmp_path, {}) == {}
    assert events.ids(tmp_path / "missing", {"FACTORY_RUN_ID": "r"}) == {"FACTORY_RUN_ID": "r"}


# --- the guide ----------------------------------------------------------------------------------

GUIDE = ROOT / "docs" / "guides" / "events.md"


def guide_rows():
    rows = {}
    for text in GUIDE.read_text().splitlines():
        cells = [cell.strip() for cell in text.strip().strip("|").split("|")]
        if text.startswith("| `") and len(cells) == 3:
            rows[cells[0].strip("`")] = set(re.findall(r"`([a-z_]+)`", cells[2]))
    return rows


def test_the_guide_has_a_row_for_every_kind_with_every_key_and_no_other_row():
    assert guide_rows() == {kind: set(keys) for kind, keys in events.KINDS.items()}


def test_the_guide_names_the_common_fields_and_holds_the_three_rules():
    text = GUIDE.read_text()
    for field in events.COMMON:
        assert f"`{field}`" in text
    for rule in ("only ever added to", "a new event, never an edit", "`null` with a `reason`"):
        assert rule in text


# --- the actor is a role, never a name ---------------------------------------------------------

def test_the_roles_are_agent_ci_and_person():
    assert events.ACTORS == ("agent", "ci", "person")


@pytest.mark.parametrize(("given", "written"), [
    ("agent", "agent"), ("person", "person"), ("ci", "ci"), ("tung", None), ("Ann Lee", None)])
def test_the_writer_keeps_the_actor_only_when_it_is_a_role(tmp_path, given, written):
    events.write_event(tmp_path, "reverted", {"pr": 1}, {**WHOLE_ENVIRON, "FACTORY_ACTOR": given})
    [made] = [json.loads(text) for text in log_of(tmp_path).read_text().splitlines()]
    assert made["actor"] == written
    assert given not in json.dumps(made) or given in events.ACTORS
    assert events.problems(made) == []


def test_a_ci_run_is_ci_whatever_the_actor_says(tmp_path):
    events.write_event(tmp_path, "reverted", {"pr": 1},
                       {**WHOLE_ENVIRON, "CI": "true", "FACTORY_ACTOR": "agent"})
    assert json.loads(log_of(tmp_path).read_text())["actor"] == "ci"


@pytest.mark.parametrize(("environ", "role"), [
    ({}, "person"), ({"FACTORY_ACTOR": "agent"}, "agent"), ({"FACTORY_ACTOR": "tung"}, "person"),
    ({"CI": "true"}, "ci")])
def test_the_actor_of_a_person_command_is_a_role_and_never_reads_the_git_name(repo, environ,
                                                                              role):
    git(repo, "config", "user.name", "Tung Thai")
    assert events.actor(environ) == role


# --- the lock between the writers and the trim of `make logs-archive`

ONE_LINE = """
import sys
sys.path.insert(0, sys.argv[1])
import events
from pathlib import Path
print("ready", flush=True)
events.write_event(Path(sys.argv[2]), "human_interaction", {"count": 7},
                   {"FACTORY_TASK_ID": "t"})
"""


def start_writer(root):
    writer = subprocess.Popen([sys.executable, "-c", ONE_LINE, str(SCRIPTS), str(root)],
                              stdout=subprocess.PIPE, text=True)
    assert writer.stdout.readline().strip() == "ready"     # its imports are done
    return writer


def test_the_lock_is_named_and_an_exclusive_lock_blocks_another_for_its_wait(tmp_path):
    assert events.LOCK == ".factory/log/events.lock"
    with events.log_lock(tmp_path, True, 1.0) as first:
        assert first is True
        started = time.monotonic()
        with events.log_lock(tmp_path, False, 0.3) as second:
            assert second is False
        assert 0.25 <= time.monotonic() - started < 3
    with events.log_lock(tmp_path, False, 1.0) as one, events.log_lock(tmp_path, False, 1.0) as two:
        assert (one, two) == (True, True)       # shared locks do not wait for each other


def test_a_lock_that_cannot_be_made_is_not_an_error(tmp_path):
    (tmp_path / ".factory").write_text("a file where a folder should be")
    with events.log_lock(tmp_path, True, 0.1) as taken:
        assert taken is False


def test_a_writer_held_by_the_trim_writes_after_it_and_its_line_is_kept(tmp_path):
    log = log_of(tmp_path)
    log.parent.mkdir(parents=True)
    log.write_text('{"old": 1}\n{"young": 2}\n')
    with events.log_lock(tmp_path, True, 1.0) as taken:
        assert taken
        writer = start_writer(tmp_path)
        time.sleep(0.3)
        assert writer.poll() is None            # it waits for the lock
        new = log.with_name("events.jsonl.new")
        new.write_text('{"young": 2}\n')
        new.replace(log)                         # the trim
        time.sleep(0.5)
    assert writer.wait(timeout=10) == 0
    found, skipped = events.read_events(log)
    assert skipped == 0
    assert [item.get("young") for item in found[:1]] == [2]
    assert [item["event"] for item in found[1:]] == ["human_interaction"]


def test_a_lock_held_for_six_seconds_makes_the_writer_write_anyway(tmp_path):
    with events.log_lock(tmp_path, True, 1.0) as taken:
        assert taken
        writer = start_writer(tmp_path)
        assert writer.wait(timeout=20) == 0
        found, _ = events.read_events(log_of(tmp_path))
        assert [item["event"] for item in found] == ["human_interaction"]
        time.sleep(1.0)                          # six seconds in all
    assert len(events.read_events(log_of(tmp_path))[0]) == 1


def test_a_new_log_is_made_with_mode_0600(tmp_path):
    events.write_event(tmp_path, "human_interaction", {"count": 1}, {})
    assert stat.S_IMODE(log_of(tmp_path).stat().st_mode) == 0o600


def test_the_guide_says_the_local_name_is_a_pseudonym_that_is_not_salted():
    text = " ".join(GUIDE.read_text().split())
    assert "a pseudonym" in text and "not salted" in text


def test_a_lock_error_that_is_not_a_busy_lock_gives_false_at_once(monkeypatch, tmp_path):
    import errno
    import fcntl

    def broken(fd, how):
        raise OSError(errno.ENOLCK, "no locks")
    monkeypatch.setattr(fcntl, "flock", broken)
    started = time.monotonic()
    with events.log_lock(tmp_path, False, events.WRITE_WAIT) as taken:
        assert taken is False
    assert time.monotonic() - started < 1
