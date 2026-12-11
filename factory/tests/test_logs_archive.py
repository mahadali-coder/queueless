"""`make logs-archive` and `make logs-restore-test`. Every log and archive here is in tmp_path."""
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import events
import logs_archive
import readiness
from gate_helpers import fake_key
from make_helpers import copy_makefiles

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 10, 14, 12, 0, 0, tzinfo=UTC)
SCANNER = "gitleaks"
SOURCE = "local-0a1b2c3d"
needs_scanner = pytest.mark.skipif(shutil.which("gitleaks") is None,
                                   reason="gitleaks is not installed")
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can write any folder")


def at(days_ago=0):
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def line(kind="check_step", data=None, days_ago=0, **changes):
    made = {"ts": at(days_ago), "event": kind, "task_id": "7", "run_id": "r1",
            "session_id": "s1", "actor": "person",
            "data": {"mode": "full", "step": "lint", "result": "pass", "duration_ms": 4}
            if data is None else data}
    made.update(changes)
    return made


def log_of(root):
    return root / ".factory" / "log" / "events.jsonl"


def write_log(root, *items):
    path = log_of(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join((item if isinstance(item, bytes) else
                               json.dumps(item).encode()) + b"\n" for item in items))
    return path


def files_under(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


# --- cleaning keeps what is known ---------------------------------------------------------------

CLEAN_CASES = [
    ("a key the kind does not list", {"mode": "full", "extra": 1}, {"mode": "full"}, 1),
    ("a label of 200 characters", {"step": "a" * 200}, {"step": "a" * 200}, 0),
    ("a label of 201 characters", {"step": "a" * 201}, {}, 1),
    ("a label with a space", {"step": "lint now"}, {}, 1),
    ("a label with a quote", {"step": "lint'"}, {}, 1),
    ("a label with a double quote", {"step": 'li"nt'}, {}, 1),
    ("a nested mapping where a number belongs", {"duration_ms": {"a": 1}}, {}, 1),
    ("a flag where a number belongs", {"duration_ms": True}, {}, 1),
    ("a number where a label belongs", {"step": 3}, {}, 1),
    ("a label of the allowed signs", {"step": "a_b.c:d/e@f-g[h]+i"},
     {"step": "a_b.c:d/e@f-g[h]+i"}, 0),
]


@pytest.mark.parametrize(("what", "data", "kept", "dropped"), CLEAN_CASES,
                         ids=[case[0] for case in CLEAN_CASES])
def test_cleaning_keeps_the_listed_keys_of_their_type_and_counts_the_rest(what, data, kept,
                                                                          dropped):
    cleaned, count = logs_archive.clean_counted(line(data=data))
    assert cleaned is not None
    assert cleaned["data"] == kept
    assert count == dropped
    assert logs_archive.clean(line(data=data)) == cleaned


def test_cleaning_keeps_the_common_fields_as_they_are():
    original = line(task_id="plan-4a", run_id="0a1b2c3d4e5f", session_id="5d1e-77", actor="ci")
    cleaned = logs_archive.clean(original)
    assert cleaned == original
    assert list(cleaned) == list(events.COMMON)


@pytest.mark.parametrize(("given", "kept"), [
    ("agent", True), ("ci", True), ("person", True), ("tung", False), ("human", False)])
def test_the_actor_stays_only_when_it_is_a_role(given, kept):
    cleaned, count = logs_archive.clean_counted(line(actor=given))
    assert cleaned is not None
    if kept:
        assert (cleaned["actor"], count) == (given, 0) and "reason" not in cleaned
    else:
        assert (cleaned["actor"], count) == (None, 1)
        assert cleaned["reason"] == logs_archive.REMOVED
        assert given not in json.dumps(cleaned)
        assert events.problems(cleaned) == []


def test_a_field_that_is_not_common_is_dropped_and_counted():
    cleaned, count = logs_archive.clean_counted({**line(), "host": "somewhere"})
    assert cleaned is not None and "host" not in cleaned and count == 1


def test_a_common_id_that_is_no_label_becomes_null_with_a_reason():
    cleaned, count = logs_archive.clean_counted(line(task_id="has a space"))
    assert cleaned is not None and cleaned["task_id"] is None and count == 1
    assert cleaned["reason"] == logs_archive.REMOVED
    assert events.problems(cleaned) == []


REASON_CASES = [
    ("not set by the caller: run_id, session_id", True),
    ("The cause (of it) is unknown, it's [old] + new: a/b@c_d.e-f", True),
    ("a" * 300, True),
    ("a" * 301, False),
    ('a "quoted" word', False),
    ("two\nlines", False),
    ("an <angle>", False),
    (42, False),
]


@pytest.mark.parametrize(("reason", "kept"), REASON_CASES)
def test_a_reason_stays_only_as_short_text_of_the_allowed_signs(reason, kept):
    cleaned, count = logs_archive.clean_counted(line(reason=reason))
    assert cleaned is not None
    assert ("reason" in cleaned) == kept
    assert count == (0 if kept else 1)
    if kept:
        assert cleaned["reason"] == reason


def test_a_dropped_reason_is_replaced_by_a_fixed_one_when_a_value_is_null():
    cleaned, count = logs_archive.clean_counted(line(run_id=None, reason='bad "one"'))
    assert cleaned is not None and cleaned["reason"] == logs_archive.REMOVED and count == 1
    assert events.problems(cleaned) == []


def test_counts_are_cleaned_at_every_depth_with_the_same_rules():
    checkers = {"spec": {"high": 1, "medium": None, "bad key": 2, "note": "has space",
                         "deep": {"ok": True, "x": [1]}}, "tests": 3}
    cleaned, count = logs_archive.clean_counted(
        line("validate_result", {"gate": "pass", "checkers": checkers}))
    assert cleaned is not None
    assert cleaned["data"]["checkers"] == {"spec": {"high": 1, "medium": None,
                                                    "deep": {"ok": True}}, "tests": 3}
    assert count == 3


def test_a_kind_the_format_does_not_know_is_none():
    assert logs_archive.clean(line("made_up_kind", {})) is None


# --- the spec's "Done when": a made-up key never reaches the archive ----------------------------

@needs_scanner
def test_a_made_up_key_in_a_field_or_a_label_never_reaches_the_archive(tmp_path):
    key = fake_key()
    write_log(tmp_path,
              line(data={"mode": "full", "step": "lint", "result": "pass", "note": key}),
              line("validate_result", {"gate": key, "spec_found": True}))
    folder = tmp_path / "archive"
    folder.mkdir()
    report = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert (report.dropped_fields, report.dropped_lines, report.written) == (1, 1, 1)
    for path in folder.rglob("*"):
        if path.is_file():
            assert key.encode() not in path.read_bytes(), path
    assert logs_archive.restore_test(folder) == []


@needs_scanner
def test_the_scan_names_the_lines_it_finds_something_in(tmp_path):
    texts = ["plain", f'{{"gate": "{fake_key()}"}}', "plain", fake_key()]
    assert logs_archive.scan(texts, SCANNER) == {1, 3}
    assert logs_archive.scan(["plain"], SCANNER) == set()


def test_a_scanner_that_cannot_run_stops_the_archive():
    with pytest.raises(logs_archive.ArchiveError):
        logs_archive.scan(["plain"], "no-such-scanner-here")


@needs_scanner
def test_the_six_line_log_gives_two_lines_and_four_skipped(tmp_path):
    good = json.dumps(line()).encode()
    write_log(tmp_path, good, b'{"ts": "2026-10', b"not json", b"\xff\xfe", b"[1, 2]", good)
    folder = tmp_path / "archive"
    folder.mkdir()
    report = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert (report.read, report.skipped, report.written, report.already_there) == (2, 4, 2, 0)
    archived = (folder / "2026-W42" / f"{SOURCE}.jsonl").read_text().splitlines()
    assert len(archived) == 2


# --- the command refuses a bad folder, and changes nothing --------------------------------------

def run_main(monkeypatch, capsys, root, *argv, **settings):
    for name in ("LOG_ARCHIVE_DIR", "LOG_KEEP_DAYS", "ARCHIVE_KEEP_MONTHS", "PRUNE", "FROM_CI"):
        monkeypatch.delenv(name, raising=False)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    code = logs_archive.main(list(argv or ["archive"]), root=root, now=NOW)
    out = capsys.readouterr()
    return code, out.out, out.err


def refused(monkeypatch, capsys, root, watch, **settings):
    log = write_log(root, line(), line(days_ago=40))
    before = log.read_bytes()
    seen = files_under(watch)
    code, _, err = run_main(monkeypatch, capsys, root, **settings)
    assert code == 2
    assert len(err.strip().splitlines()) == 1, err
    assert log.read_bytes() == before
    assert files_under(watch) == seen
    return err


def test_no_archive_folder_set_is_one_line_and_exit_2(monkeypatch, capsys, tmp_path):
    root = tmp_path / "repo"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "config.env").write_text("LOG_ARCHIVE_DIR=\n")
    err = refused(monkeypatch, capsys, root, tmp_path)
    assert "LOG_ARCHIVE_DIR" in err


def test_a_folder_that_does_not_exist_is_one_line_and_exit_2(monkeypatch, capsys, tmp_path):
    err = refused(monkeypatch, capsys, tmp_path / "repo", tmp_path,
                  LOG_ARCHIVE_DIR=str(tmp_path / "nowhere"))
    assert "does not exist" in err


@not_root
def test_a_folder_that_cannot_be_written_is_one_line_and_exit_2(monkeypatch, capsys, tmp_path):
    folder = tmp_path / "locked"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        err = refused(monkeypatch, capsys, tmp_path / "repo", tmp_path,
                      LOG_ARCHIVE_DIR=str(folder))
    finally:
        folder.chmod(0o700)
    assert "cannot be written" in err


def test_a_folder_in_the_repository_that_git_does_not_ignore_is_refused(monkeypatch, capsys,
                                                                         repo):
    folder = repo / "kept-logs"
    folder.mkdir()
    err = refused(monkeypatch, capsys, repo, repo, LOG_ARCHIVE_DIR=str(folder))
    assert "ignore" in err


@needs_scanner
def test_a_folder_in_the_repository_that_git_ignores_is_fine(monkeypatch, capsys, repo):
    (repo / ".gitignore").write_text(".factory/log/\n.env\nkept-logs/\n")
    folder = repo / "kept-logs"
    folder.mkdir()
    write_log(repo, line())
    code, out, _ = run_main(monkeypatch, capsys, repo, LOG_ARCHIVE_DIR=str(folder))
    assert code == 0, out
    assert (folder / "2026-W42" / f"{logs_archive.source_name({})}.jsonl").is_file()


@needs_scanner
def test_archived_twice_the_second_run_writes_nothing_and_trims_nothing_new(tmp_path):
    write_log(tmp_path, line(), line(days_ago=40), line(days_ago=1))
    folder = tmp_path / "archive"
    folder.mkdir()
    first = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert (first.written, first.trimmed) == (3, 1)
    files = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    second = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert (second.written, second.already_there, second.trimmed) == (0, 2, 0)
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == files


@needs_scanner
def test_two_lines_that_are_the_same_are_both_kept_and_not_added_again(tmp_path):
    write_log(tmp_path, line(), line())
    folder = tmp_path / "archive"
    folder.mkdir()
    assert logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER).written == 2
    assert logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER).written == 0
    assert len((folder / "2026-W42" / f"{SOURCE}.jsonl").read_text().splitlines()) == 2


@needs_scanner
@not_root
def test_a_run_that_fails_after_week_one_leaves_the_log_whole_and_no_new_file(monkeypatch,
                                                                             capsys, tmp_path):
    root = tmp_path / "repo"
    log = write_log(root, line(days_ago=50), line(days_ago=40))
    before = log.read_bytes()
    folder = tmp_path / "archive"
    second = folder / logs_archive.week(at(40))
    second.mkdir(parents=True)
    second.chmod(0o500)
    try:
        code, _, err = run_main(monkeypatch, capsys, root, LOG_ARCHIVE_DIR=str(folder))
    finally:
        second.chmod(0o700)
    assert code == 2 and len(err.strip().splitlines()) == 1, err
    assert log.read_bytes() == before
    assert (folder / logs_archive.week(at(50)) / f"{logs_archive.source_name({})}.jsonl").is_file()
    assert not [p for p in tmp_path.rglob("*.new")]


# --- trimming: only what is in the archive and was read back ------------------------------------

@needs_scanner
def test_old_lines_leave_the_local_log_only_once_they_are_in_the_archive(tmp_path):
    old, new = line(days_ago=40), line(days_ago=2)
    unknown_old = line("made_up_kind", {}, days_ago=45)
    write_log(tmp_path, old, unknown_old, new)
    folder = tmp_path / "archive"
    folder.mkdir()
    report = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert (report.trimmed, report.deleted_unarchived) == (1, 1)
    kept = [json.loads(text) for text in log_of(tmp_path).read_text().splitlines()]
    assert kept == [new]     # an old line that is not in the archive is deleted, not copied
    archived = (folder / logs_archive.week(at(40)) / f"{SOURCE}.jsonl").read_text()
    assert json.loads(archived.splitlines()[0]) == old


@needs_scanner
def test_a_read_back_that_does_not_match_trims_nothing_and_exits_2(monkeypatch, capsys,
                                                                  tmp_path):
    root = tmp_path / "repo"
    log = write_log(root, line(days_ago=40), line())
    before = log.read_bytes()
    folder = tmp_path / "archive"
    folder.mkdir()
    monkeypatch.setattr(logs_archive, "_read_back", lambda path: b"a damaged copy\n")
    code, _, err = run_main(monkeypatch, capsys, root, LOG_ARCHIVE_DIR=str(folder))
    assert code == 2 and len(err.strip().splitlines()) == 1, err
    assert "read back" in err
    assert log.read_bytes() == before


@needs_scanner
def test_old_lines_that_cannot_be_archived_are_deleted_and_counted_by_reason(monkeypatch,
                                                                             capsys, tmp_path):
    root = tmp_path / "repo"
    secret = fake_key()
    log = write_log(root,
                    line("made_up_kind", {}, days_ago=45),                # old, unknown kind
                    b"not json, written between old lines",               # old: between them
                    line("validate_result", {"gate": secret}, days_ago=40),   # old, scan
                    line(days_ago=40),                                    # old, archived
                    b"not json, among the new lines",                     # not old
                    line("made_up_kind", {}, days_ago=2),                 # not old
                    line(days_ago=1))
    folder = tmp_path / "archive"
    folder.mkdir()
    code, out, err = run_main(monkeypatch, capsys, root, LOG_ARCHIVE_DIR=str(folder))
    assert code == 0, err
    lines = [text for text in out.splitlines() if "could not be archived" in text]
    assert len(lines) == 1 and lines[0].startswith(
        "logs-archive: 3 lines older than 30 days could not be archived and were deleted (")
    for reason in ("not valid JSON: 1", "not a known event: 1", "secret scan: 1"):
        assert reason in lines[0]
    assert "stay" not in lines[0] and "by hand" not in out
    assert len(log.read_text().splitlines()) == 3     # the not-old lines are all that is left
    assert secret not in out + err + log.read_text()
    assert "written between old lines" not in out and "made_up_kind" not in out
    assert secret not in "".join(p.read_text() for p in folder.rglob("*") if p.is_file())
    report = logs_archive.archive(root, folder, SOURCE, NOW, 30, SCANNER)
    assert report.deleted_unarchived == 0     # nothing old is left to delete


@needs_scanner
def test_an_old_line_that_cannot_be_archived_is_gone_and_not_in_the_archive(tmp_path):
    secret = fake_key()
    bad = line("validate_result", {"gate": secret}, days_ago=40)
    write_log(tmp_path, bad, line(days_ago=40), line(days_ago=1))
    folder = tmp_path / "archive"
    folder.mkdir()
    report = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert (report.deleted_unarchived, report.trimmed) == (1, 1)
    assert secret not in log_of(tmp_path).read_text()
    assert secret not in "".join(p.read_text() for p in folder.rglob("*") if p.is_file())


@needs_scanner
def test_a_young_line_that_cannot_be_archived_stays(tmp_path):
    write_log(tmp_path, line(days_ago=40), line("made_up_kind", {}, days_ago=2), b"not json")
    folder = tmp_path / "archive"
    folder.mkdir()
    report = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert (report.deleted_unarchived, report.trimmed) == (0, 1)
    assert len(log_of(tmp_path).read_text().splitlines()) == 2


@needs_scanner
def test_when_the_read_back_fails_an_old_unarchivable_line_stays(monkeypatch, capsys, tmp_path):
    root = tmp_path / "repo"
    log = write_log(root, line("made_up_kind", {}, days_ago=45), line(days_ago=40), line())
    before = log.read_bytes()
    folder = tmp_path / "archive"
    folder.mkdir()
    monkeypatch.setattr(logs_archive, "_read_back", lambda path: b"a damaged copy\n")
    code, out, err = run_main(monkeypatch, capsys, root, LOG_ARCHIVE_DIR=str(folder))
    assert code == 2 and "deleted" not in out
    assert log.read_bytes() == before


@needs_scanner
@pytest.mark.parametrize("order", [
    ("fresh", "garbage", "old"),     # an out-of-order old line after: the garbage stays
    ("old", "garbage", "old"),       # between two old lines: deleted
    ("garbage", "old", "old"),       # nothing dated before it: stays
    ("old", "old", "garbage"),       # nothing dated after it: stays
])
def test_a_line_without_a_time_is_old_only_between_two_old_dated_lines(tmp_path, order):
    parts = {"fresh": line(days_ago=1), "old": line(days_ago=40), "garbage": b"{garbage"}
    write_log(tmp_path, *(parts[name] for name in order))
    folder = tmp_path / "archive"
    folder.mkdir()
    report = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    deleted = order == ("old", "garbage", "old")
    assert report.deleted_unarchived == int(deleted)
    assert (b"{garbage" in log_of(tmp_path).read_bytes()) == (not deleted)


@needs_scanner
def test_no_line_about_unarchived_lines_when_there_are_none(monkeypatch, capsys, tmp_path):
    root = tmp_path / "repo"
    write_log(root, line(days_ago=40), line("made_up_kind", {}, days_ago=2))
    folder = tmp_path / "archive"
    folder.mkdir()
    code, out, _ = run_main(monkeypatch, capsys, root, LOG_ARCHIVE_DIR=str(folder))
    assert code == 0 and "could not be archived" not in out


@needs_scanner
@pytest.mark.parametrize("damage", ["a changed byte", "no hash file"])
def test_a_week_that_does_not_match_its_hash_is_refused_and_nothing_is_written(
        monkeypatch, capsys, tmp_path, damage):
    root = tmp_path / "repo"
    folder = tmp_path / "archive"
    folder.mkdir()
    write_log(root, line(days_ago=3))
    assert logs_archive.archive(root, folder, SOURCE, NOW, 30, SCANNER).written == 1
    name = logs_archive.week(at(3))
    target = folder / name / f"{SOURCE}.jsonl"
    if damage == "a changed byte":
        data = bytearray(target.read_bytes())
        data[5] ^= 1
        target.write_bytes(bytes(data))
    else:
        target.with_suffix(".sha256").unlink()
    log = write_log(root, line(days_ago=3), line(days_ago=40), line(days_ago=2))
    before = log.read_bytes()
    files = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    with pytest.raises(logs_archive.ArchiveError) as caught:
        logs_archive.archive(root, folder, SOURCE, NOW, 30, SCANNER)
    assert str(caught.value) == (f"week {name} of {SOURCE} does not match its hash; "
                                 "run make logs-restore-test.")
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == files
    assert log.read_bytes() == before
    assert not list(folder.rglob("*.new"))


def test_the_week_is_the_iso_week_in_utc_also_at_the_turn_of_the_year():
    assert logs_archive.week("2026-10-14T10:00:00Z") == "2026-W42"
    assert logs_archive.week("2026-12-31T10:00:00Z") == "2026-W53"
    assert logs_archive.week("2027-01-01T10:00:00Z") == "2026-W53"
    assert logs_archive.week("2027-01-04T00:00:00Z") == "2027-W01"


def test_the_source_is_a_hash_and_never_the_host_or_user_name():
    import getpass
    import socket
    name = logs_archive.source_name({})
    assert re.fullmatch(r"local-[0-9a-f]{8}", name)
    assert socket.gethostname() not in name and getpass.getuser() not in name
    assert logs_archive.source_name({"CI": "true", "GITHUB_RUN_NUMBER": "17"}) == "ci-17"


# --- the restore test ---------------------------------------------------------------------------

def stored(folder, *items, week="2026-W42", source=SOURCE):
    target = folder / week / f"{source}.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    data = b"".join(json.dumps(item).encode() + b"\n" for item in items)
    target.write_bytes(data)
    (folder / week / f"{source}.sha256").write_text(
        f"{hashlib.sha256(data).hexdigest()}  {source}.jsonl\n")
    return target


def test_a_good_archive_passes_the_restore_test(tmp_path):
    stored(tmp_path, line(), line())
    assert logs_archive.restore_test(tmp_path) == []


def test_the_restore_test_names_a_file_with_a_changed_byte(tmp_path):
    target = stored(tmp_path, line())
    data = bytearray(target.read_bytes())
    data[5] ^= 1
    target.write_bytes(bytes(data))
    found = logs_archive.restore_test(tmp_path)
    assert len(found) == 1 and f"2026-W42/{SOURCE}.jsonl" in found[0]


def test_the_restore_test_names_a_file_without_its_hash(tmp_path):
    stored(tmp_path, line())
    (tmp_path / "2026-W42" / f"{SOURCE}.sha256").unlink()
    found = logs_archive.restore_test(tmp_path)
    assert len(found) == 1 and f"2026-W42/{SOURCE}.jsonl" in found[0]


def test_the_restore_test_names_a_line_with_a_problem_and_not_its_text(tmp_path):
    stored(tmp_path, line(), line(data={"secret_looking": "zz-unique-value"}))
    found = logs_archive.restore_test(tmp_path)
    assert len(found) == 1 and f"2026-W42/{SOURCE}.jsonl" in found[0] and "line 2" in found[0]
    assert "zz-unique-value" not in found[0] and "secret_looking" not in found[0]


def test_the_restore_test_command_says_each_problem_and_exits_2(monkeypatch, capsys, tmp_path):
    folder = tmp_path / "archive"
    stored(folder, line())
    (folder / "2026-W42" / f"{SOURCE}.sha256").unlink()
    code, _, err = run_main(monkeypatch, capsys, tmp_path, "restore-test",
                            LOG_ARCHIVE_DIR=str(folder))
    assert code == 2 and len(err.strip().splitlines()) == 1
    stored(folder, line())
    code, out, _ = run_main(monkeypatch, capsys, tmp_path, "restore-test",
                            LOG_ARCHIVE_DIR=str(folder))
    assert code == 0 and "1 week" in out


# --- old weeks: listed, and deleted only with PRUNE=yes -----------------------------------------

def week_ago(months):
    return logs_archive.week(at(int(months * 30.44)))


def test_a_week_13_months_old_is_old_and_one_11_months_old_is_not(tmp_path):
    old, young = tmp_path / week_ago(13), tmp_path / week_ago(11)
    old.mkdir()
    young.mkdir()
    assert logs_archive.old_weeks(tmp_path, NOW, 12) == [old]


@needs_scanner
def test_old_weeks_are_listed_and_deleted_only_with_prune_yes(monkeypatch, capsys, tmp_path):
    folder = tmp_path / "archive"
    old = folder / week_ago(13)
    stored(folder, line(), week=old.name)
    root = tmp_path / "repo"
    write_log(root, line())
    code, out, _ = run_main(monkeypatch, capsys, root, LOG_ARCHIVE_DIR=str(folder))
    assert code == 0 and old.name in out and old.is_dir()
    code, out, _ = run_main(monkeypatch, capsys, root, LOG_ARCHIVE_DIR=str(folder),
                            PRUNE="yes")
    assert code == 0 and old.name in out and not old.exists()
    assert (folder / "2026-W42").is_dir()


# --- the settings and the make targets ----------------------------------------------------------

def test_the_three_settings_are_in_the_settings_file_and_the_gate_guide():
    config = (ROOT / ".factory" / "config.env").read_text()
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    assert re.search(r"^LOG_ARCHIVE_DIR=$", config, re.M)
    assert re.search(r"^LOG_KEEP_DAYS=30$", config, re.M)
    assert re.search(r"^ARCHIVE_KEEP_MONTHS=12$", config, re.M)
    for name in ("LOG_ARCHIVE_DIR", "LOG_KEEP_DAYS", "ARCHIVE_KEEP_MONTHS"):
        assert f"`{name}`" in guide, name


def test_the_settings_file_values_are_what_the_command_reads(monkeypatch, tmp_path):
    for name in ("LOG_KEEP_DAYS", "ARCHIVE_KEEP_MONTHS"):
        monkeypatch.delenv(name, raising=False)
    assert logs_archive.settings(ROOT)[1:] == (30, 12)


@pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")
@pytest.mark.parametrize("target", ["logs-archive", "logs-restore-test"])
def test_the_makefile_passes_prune_and_the_folder_through_the_environment(tmp_path, target):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text(
        "import json, os, sys; print(json.dumps([sys.argv[1:], os.environ.get('PRUNE'),"
        " os.environ.get('LOG_ARCHIVE_DIR'), os.environ.get('FROM_CI')]))")
    odd = "a dir;touch pwned"
    done = subprocess.run(
        ["make", "-s", target, f"FACTORY_RUN=python3 {tmp_path / 'show.py'}", "PRUNE=yes",
         f"LOG_ARCHIVE_DIR={odd}", "FROM_CI=yes;touch pwned"], cwd=tmp_path,
        capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    argv, prune, folder, from_ci = json.loads(done.stdout.splitlines()[-1])
    assert argv[-1] == ("archive" if target == "logs-archive" else "restore-test")
    assert folder == odd and not (tmp_path / "pwned").exists()
    if target == "logs-archive":
        assert prune == "yes" and from_ci == "yes;touch pwned"


def test_the_guides_say_what_the_archive_does_and_who_runs_it():
    guide = (ROOT / "docs" / "guides" / "events.md").read_text()
    for part in ("make logs-archive", "make logs-restore-test", "LOG_KEEP_DAYS",
                 "ARCHIVE_KEEP_MONTHS", "PRUNE=yes", "a person"):
        assert part in guide, part
    rules = (ROOT / "docs" / "guides" / "data-rules.md").read_text()
    assert "There is no script for it yet." not in rules
    assert "make logs-archive" in rules and "`LOG_ARCHIVE_DIR`" in rules
    assert "not a proof" in rules



# --- CI keeps the gate's events (step P4-S4a) ---------------------------------------------------

def ci_out(capsys, root, out):
    code = logs_archive.main(["--ci-out", str(out), "--root", str(root)])
    printed = capsys.readouterr()
    return code, printed.out + printed.err


@needs_scanner
def test_ci_out_keeps_the_cleaned_lines_and_never_a_planted_key(capsys, tmp_path):
    key = fake_key()
    write_log(tmp_path, line(), line("validate_result", {"gate": key}),
              line(data={"mode": "full", "step": "lint", "note": key}), b"not json")
    out = tmp_path / "temp" / "factory-events.jsonl"
    out.parent.mkdir()
    code, printed = ci_out(capsys, tmp_path, out)
    assert code == 0, printed
    assert len(printed.strip().splitlines()) == 1
    assert key not in printed and key.encode() not in out.read_bytes()
    kept = [json.loads(text) for text in out.read_text().splitlines()]
    assert kept == [line(), line(data={"mode": "full", "step": "lint"})]
    assert not list(out.parent.glob("*.new"))


@pytest.mark.parametrize("link", ["the log", "the log folder", "the .factory folder"])
def test_ci_out_never_follows_a_link_and_ends_well(capsys, tmp_path, link):
    elsewhere = tmp_path / "elsewhere"
    write_log(elsewhere, line())
    root = tmp_path / "change"
    if link == "the log":
        log_of(root).parent.mkdir(parents=True)
        log_of(root).symlink_to(log_of(elsewhere))
    elif link == "the log folder":
        (root / ".factory").mkdir(parents=True)
        (root / ".factory" / "log").symlink_to(log_of(elsewhere).parent)
    else:
        root.mkdir()
        (root / ".factory").symlink_to(elsewhere / ".factory")
    out = tmp_path / "factory-events.jsonl"
    code, printed = ci_out(capsys, root, out)
    assert code == 0
    assert len(printed.strip().splitlines()) == 1 and "link" in printed
    assert not out.exists()


def test_ci_out_does_not_wait_on_a_pipe_in_place_of_the_log(capsys, tmp_path):
    log_of(tmp_path).parent.mkdir(parents=True)
    os.mkfifo(log_of(tmp_path))
    out = tmp_path / "factory-events.jsonl"
    code, printed = ci_out(capsys, tmp_path, out)
    assert code == 0 and "not a plain file" in printed and not out.exists()


def test_ci_out_with_no_log_says_so_and_removes_an_old_file(capsys, tmp_path):
    out = tmp_path / "factory-events.jsonl"
    out.write_text("planted before the step ran\n")
    code, printed = ci_out(capsys, tmp_path / "change", out)
    assert code == 0
    assert len(printed.strip().splitlines()) == 1 and "no event log" in printed
    assert not out.exists()


def test_ci_out_does_not_write_through_a_link_at_the_output(capsys, tmp_path, monkeypatch):
    write_log(tmp_path, line())
    target = tmp_path / "target.txt"
    target.write_text("keep me\n")
    out = tmp_path / "factory-events.jsonl"
    out.symlink_to(target)
    monkeypatch.setattr(logs_archive, "scan", lambda lines, scanner: set())
    code, _ = ci_out(capsys, tmp_path, out)
    assert code == 0
    assert target.read_text() == "keep me\n"
    assert not out.is_symlink() and out.read_text().strip() == json.dumps(line())


def test_ci_out_with_a_scanner_that_does_not_run_writes_nothing_and_ends_well(capsys, tmp_path,
                                                                               monkeypatch):
    write_log(tmp_path, line())
    monkeypatch.setenv("SECRET_SCAN_CMD", "no-such-scanner-here")
    out = tmp_path / "factory-events.jsonl"
    code, printed = ci_out(capsys, tmp_path, out)
    assert code == 0 and len(printed.strip().splitlines()) == 1
    assert not out.exists()


def test_ci_out_takes_the_scanner_from_the_gate_and_never_from_the_change(capsys, tmp_path,
                                                                          monkeypatch):
    write_log(tmp_path, line())
    (tmp_path / ".factory" / "config.env").write_text("SECRET_SCAN_CMD=touch pwned;gitleaks\n")
    monkeypatch.delenv("SECRET_SCAN_CMD", raising=False)
    seen = []
    monkeypatch.setattr(logs_archive, "scan", lambda lines, scanner: seen.append(scanner) or set())
    code, _ = ci_out(capsys, tmp_path, tmp_path / "out.jsonl")
    assert code == 0 and seen == [logs_archive.progress_check.read_setting(
        logs_archive.DEFAULT_ROOT, "SECRET_SCAN_CMD", "gitleaks")]


def test_ci_out_ends_well_whatever_fails(capsys, tmp_path, monkeypatch):
    write_log(tmp_path, line())

    def broken(lines, scanner):
        raise RuntimeError("something unexpected " + fake_key())
    monkeypatch.setattr(logs_archive, "scan", broken)
    code, printed = ci_out(capsys, tmp_path, tmp_path / "out.jsonl")
    assert code == 0 and len(printed.strip().splitlines()) == 1
    assert "unexpected" not in printed and not (tmp_path / "out.jsonl").exists()


# --- make logs-archive FROM_CI=yes --------------------------------------------------------------

def stand_in_gh(runs, artifacts):
    """`gh` for `run list` and `run download`. `artifacts` maps a run ID to the bytes of its
    factory-events.jsonl; a run that is not in it has no artifact."""
    calls = []

    def gh(args):
        calls.append(list(args))
        if args[:2] == ["run", "list"]:
            return 0, json.dumps(runs)
        if args[:2] == ["run", "download"]:
            data = artifacts.get(args[2])
            if data is None:
                return 1, "no valid artifacts found to download"
            folder = Path(args[args.index("--dir") + 1])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "factory-events.jsonl").write_bytes(data)
            return 0, ""
        return 1, "unknown"
    gh.calls = calls
    return gh


def from_ci(monkeypatch, capsys, root, gh, **settings):
    for name in ("LOG_ARCHIVE_DIR", "LOG_KEEP_DAYS", "ARCHIVE_KEEP_MONTHS", "PRUNE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FROM_CI", "yes")
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    tools = None if gh is None else readiness.Tools(gh=gh, run_tests=lambda repo: None)
    root.mkdir(exist_ok=True)
    code = logs_archive.main(["archive"], root=root, now=NOW, tools=tools)
    printed = capsys.readouterr()
    return code, printed.out, printed.err


def run_of(number, days_ago=1):
    return {"number": number, "databaseId": 9000 + number, "createdAt": at(days_ago)}


@needs_scanner
def test_from_ci_fetches_only_the_runs_the_archive_does_not_have(monkeypatch, capsys, tmp_path):
    folder = tmp_path / "archive"
    folder.mkdir()
    stored(folder, line(), source="ci-11")
    key = fake_key()
    data = (json.dumps(line()) + "\n" + json.dumps(line("validate_result", {"gate": key}))
            + "\n").encode()
    gh = stand_in_gh([run_of(11), run_of(12)], {"9011": data, "9012": data})
    root = tmp_path / "repo"
    root.mkdir()
    code, out, err = from_ci(monkeypatch, capsys, root, gh, LOG_ARCHIVE_DIR=str(folder))
    assert code == 0, err
    downloads = [call for call in gh.calls if call[:2] == ["run", "download"]]
    assert downloads == [["run", "download", "9012", "--name", "factory-events", "--dir",
                          downloads[0][-1]]]
    fetched = folder / "2026-W42" / "ci-12.jsonl"
    assert [json.loads(text) for text in fetched.read_text().splitlines()] == [line()]
    assert key not in out + err and key.encode() not in fetched.read_bytes()
    assert logs_archive.restore_test(folder) == []
    assert not log_of(root).exists()          # the local log is not touched
    (listed,) = [call for call in gh.calls if call[:2] == ["run", "list"]]
    assert listed[listed.index("--workflow") + 1] == "factory-check"
    assert listed[listed.index("--created") + 1] == ">=" + (NOW - timedelta(days=90)).strftime(
        "%Y-%m-%d")


@needs_scanner
def test_from_ci_a_run_without_an_artifact_is_counted_and_the_rest_is_kept(monkeypatch, capsys,
                                                                          tmp_path):
    folder = tmp_path / "archive"
    folder.mkdir()
    gh = stand_in_gh([run_of(5), run_of(6)], {"9006": (json.dumps(line()) + "\n").encode()})
    code, out, err = from_ci(monkeypatch, capsys, tmp_path / "repo", gh,
                             LOG_ARCHIVE_DIR=str(folder))
    assert code == 0, err
    assert (folder / "2026-W42" / "ci-6.jsonl").is_file()
    assert not (folder / "2026-W42" / "ci-5.jsonl").exists()
    assert "1 had no events" in out


def test_from_ci_without_gh_is_one_line_and_exit_0(monkeypatch, capsys, tmp_path):
    folder = tmp_path / "archive"
    folder.mkdir()
    code, out, err = from_ci(monkeypatch, capsys, tmp_path / "repo", lambda args: None,
                             LOG_ARCHIVE_DIR=str(folder))
    assert code == 0
    assert len((out + err).strip().splitlines()) == 1 and "gh" in out + err
    assert files_under(folder) == []


def test_from_ci_with_gh_that_fails_is_one_line_and_exit_0(monkeypatch, capsys, tmp_path):
    folder = tmp_path / "archive"
    folder.mkdir()
    code, out, err = from_ci(monkeypatch, capsys, tmp_path / "repo", lambda args: (1, "HTTP 502"),
                             LOG_ARCHIVE_DIR=str(folder))
    assert code == 0 and len((out + err).strip().splitlines()) == 1
    assert files_under(folder) == []


def test_from_ci_takes_no_run_number_that_is_not_a_number(monkeypatch, capsys, tmp_path):
    folder = tmp_path / "archive"
    folder.mkdir()
    gh = stand_in_gh([{"number": "1/../../x", "databaseId": 1, "createdAt": at(1)},
                      {"number": 3, "databaseId": "1; touch pwned", "createdAt": at(1)}], {})
    code, _, _ = from_ci(monkeypatch, capsys, tmp_path / "repo", gh, LOG_ARCHIVE_DIR=str(folder))
    assert code == 0
    assert not [call for call in gh.calls if call[:2] == ["run", "download"]]


def test_the_guides_say_how_ci_keeps_its_events():
    guide = (ROOT / "docs" / "guides" / "events.md").read_text()
    part = guide.split("## Events from CI", 1)[1].split("\n## ", 1)[0]
    for words in ("factory-events", "90 days", "FROM_CI=yes", "gh run download",
                  "Not verified", "free plan"):
        assert words in part, words
    gate = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    assert "`FROM_CI`" in gate and "factory-events" in gate.split("## In CI", 1)[1]


# --- plan 4b task 1: the lock, old session files, a lone hash file -------------------------------

class RecordingLock:
    """A stand-in for events.log_lock: records how it was asked, and looks at the log."""
    def __init__(self, log):
        self.log, self.calls, self.inside = log, [], []

    def __call__(self, root, exclusive, wait):
        from contextlib import contextmanager

        @contextmanager
        def held():
            self.calls.append((root, exclusive, wait))
            self.inside.append(self.log.read_bytes())    # the log is still whole when it is taken
            yield True
        return held()


@needs_scanner
def test_the_trim_takes_the_exclusive_lock(monkeypatch, tmp_path):
    log = write_log(tmp_path, line(), line(days_ago=40))
    folder = tmp_path / "archive"
    folder.mkdir()
    lock = RecordingLock(log)
    monkeypatch.setattr(events, "log_lock", lock)
    report = logs_archive.archive(tmp_path, folder, SOURCE, NOW, 30, SCANNER)
    assert report.trimmed == 1
    assert [(root, exclusive) for root, exclusive, _ in lock.calls] == [(tmp_path, True)]
    assert len(lock.inside[0].splitlines()) == 2


def test_a_trim_that_cannot_take_the_lock_trims_nothing_and_says_so(monkeypatch, tmp_path):
    log = write_log(tmp_path, line(), line(days_ago=40))
    raw = log.read_bytes()
    from contextlib import contextmanager

    @contextmanager
    def never(root, exclusive, wait):
        yield False
    monkeypatch.setattr(events, "log_lock", never)
    with pytest.raises(logs_archive.ArchiveError, match="lock"):
        logs_archive._trim(log, raw, [raw.splitlines(keepends=True)[0]])
    assert log.read_bytes() == raw


def make_old(path, days):
    when = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (when, when))


def test_old_run_and_prompt_files_are_removed_and_new_ones_stay(monkeypatch, capsys, tmp_path):
    root = tmp_path / "repo"
    write_log(root, line())
    folder = tmp_path / "archive"
    (root / ".factory" / "config.env").write_text(f"LOG_ARCHIVE_DIR={folder}\n")
    folder.mkdir()
    logs = root / ".factory" / "log"
    for name, days in (("run-s1", 40), ("prompts-s1", 40), ("run-s2", 3), ("prompts-s2", 3),
                       ("usage-s1", 40), ("events.jsonl.keep", 40)):
        (logs / name).write_text("x\n")
        make_old(logs / name, days)
    code, out, err = run_main(monkeypatch, capsys, root)
    assert code == 0, err
    assert sorted(p.name for p in logs.iterdir() if p.name != "events.jsonl") == [
        "events.jsonl.keep", "prompts-s2", "run-s2", "usage-s1"]
    assert "removed 2 session files" in out


@needs_scanner
def test_a_hash_file_without_its_log_is_one_line_and_nothing_is_written(monkeypatch, capsys,
                                                                       tmp_path):
    root = tmp_path / "repo"
    folder = tmp_path / "archive"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "config.env").write_text(f"LOG_ARCHIVE_DIR={folder}\n")
    monkeypatch.setattr(logs_archive, "source_name", lambda environ: SOURCE)
    stored(folder, line())
    (folder / "2026-W42" / f"{SOURCE}.jsonl").unlink()
    err = refused(monkeypatch, capsys, root, folder)
    assert "2026-W42" in err and "no " in err and ".jsonl" in err


def test_session_files_are_not_removed_through_a_linked_log_folder(tmp_path):
    root = tmp_path / "repo"
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "run-s1").write_text("x\n")
    make_old(outside / "run-s1", 90)
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "log").symlink_to(outside)
    assert logs_archive.remove_old_session_files(root, NOW, 30) == 0
    assert (outside / "run-s1").exists()
