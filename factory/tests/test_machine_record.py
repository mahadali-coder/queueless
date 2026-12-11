import json
from pathlib import Path

import pytest

import machine_record
from machine_record import Program, Record, RecordError

ROOT = Path(__file__).resolve().parents[2]
FULL = Record(setups=("claude-code", "qwen-code"),
              programs=(Program("gh", "apt-get install -y gh", True),
                        Program("pnpm", "curl ... | sh")),
              files=(".env", ".qwen/settings.json"), hooks_known=True, hooks_before="mine")


def write(root, text):
    (root / ".factory").mkdir(exist_ok=True)
    (root / machine_record.FILE).write_text(text, encoding="utf-8")


def test_no_file_is_no_record(tmp_path):
    assert machine_record.load(tmp_path) is None


def test_a_record_comes_back_as_it_was_saved(tmp_path):
    assert machine_record.save(tmp_path, FULL) is True
    assert machine_record.load(tmp_path) == FULL
    assert json.loads((tmp_path / machine_record.FILE).read_text(encoding="utf-8"))[
        "version"] == machine_record.VERSION


def test_saving_the_same_record_again_does_not_touch_the_file(tmp_path):
    machine_record.save(tmp_path, FULL)
    path = tmp_path / machine_record.FILE
    before = path.stat().st_mtime_ns
    assert machine_record.save(tmp_path, FULL) is False
    assert path.stat().st_mtime_ns == before
    assert [item.name for item in path.parent.iterdir()] == ["machine.json"]   # no draft is left


def test_a_setup_a_program_and_a_file_are_listed_once():
    record = Record().with_setup("a").with_setup("a").with_setup("b")
    record = record.with_program(Program("x", "one")).with_program(Program("x", "two"))
    record = record.with_files(["f", "g"]).with_files(["g", "h", "h"])
    assert record.setups == ("a", "b") and record.files == ("f", "g", "h")
    assert record.programs == (Program("x", "one"),)


def test_the_hooks_setting_keeps_the_first_value_it_was_given():
    record = Record().with_hooks(None).with_hooks(".githooks")
    assert (record.hooks_known, record.hooks_before) == (True, None)
    assert Record().with_hooks("mine").with_hooks(".githooks").hooks_before == "mine"


GOOD = json.loads(machine_record.to_text(FULL))


def changed(**parts):
    return json.dumps({**GOOD, **parts})


@pytest.mark.parametrize("text", [
    "", "not json {", "[]", '"text"', "null",
    json.dumps({key: value for key, value in GOOD.items() if key != "version"}),
    changed(version=machine_record.VERSION + 1), changed(version=0), changed(version="1"),
    changed(version=True),
    json.dumps({key: value for key, value in GOOD.items() if key != "files"}),
    changed(extra=1), changed(setups="claude-code"), changed(setups=[1]), changed(files=[""]),
    changed(programs=[{"name": "x"}]), changed(programs=[{"name": "x", "command": "c",
                                                           "sudo": "yes"}]),
    changed(git_hooks=None), changed(git_hooks={"known": True}),
    changed(git_hooks={"known": "yes", "before": None}),
])
def test_a_record_that_cannot_be_used_is_refused_and_never_quoted(tmp_path, text):
    write(tmp_path, text)
    with pytest.raises(RecordError) as error:
        machine_record.load(tmp_path)
    assert machine_record.FILE in str(error.value)
    assert "curl ... | sh" not in str(error.value)


@pytest.mark.parametrize("name", ["/etc/passwd", "../outside.txt", "a/../../b", ".."])
def test_a_file_name_that_leaves_the_repository_is_refused(tmp_path, name):
    write(tmp_path, changed(files=[name]))
    with pytest.raises(RecordError, match="not inside this repository"):
        machine_record.load(tmp_path)


def test_a_record_that_is_a_folder_is_refused(tmp_path):
    (tmp_path / machine_record.FILE).mkdir(parents=True)
    with pytest.raises(RecordError, match="cannot be read"):
        machine_record.load(tmp_path)


def test_remove_takes_the_file_away_and_is_quiet_without_one(tmp_path):
    machine_record.save(tmp_path, FULL)
    machine_record.remove(tmp_path)
    machine_record.remove(tmp_path)
    assert machine_record.load(tmp_path) is None


def test_the_record_has_no_place_for_an_address_a_model_or_a_key():
    names = {field.name for field in machine_record.dataclasses.fields(Record)}
    # #432: start_files holds only names from shell_path.START_FILES (test_shell_path.py).
    assert names == {"setups", "programs", "files", "hooks_known", "hooks_before",
                     "start_files", "created_start_files"}
    assert set(GOOD) == {"version", "setups", "programs", "files", "git_hooks"}


def test_git_ignores_the_record():
    assert machine_record.FILE in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


# --- found by the final review (P2-S33): the draft of the record ---------------------------

def test_a_link_planted_at_the_old_draft_name_is_not_followed(tmp_path):
    (tmp_path / ".factory").mkdir()
    other = tmp_path / "notes.md"
    other.write_text("mine\n")
    (tmp_path / ".factory" / "machine.json.new").symlink_to(other)
    assert machine_record.save(tmp_path, Record(setups=("qwen-code",)))
    assert other.read_text() == "mine\n"
    path = tmp_path / machine_record.FILE
    assert path.is_file() and not path.is_symlink()
    assert machine_record.load(tmp_path).setups == ("qwen-code",)


def test_a_draft_of_the_record_is_not_left_behind_and_git_ignores_such_a_name(tmp_path,
                                                                              monkeypatch):
    def broken(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(machine_record.os, "replace", broken)
    with pytest.raises(OSError):
        machine_record.save(tmp_path, Record(setups=("qwen-code",)))
    assert list((tmp_path / ".factory").iterdir()) == []
    root = Path(machine_record.__file__).resolve().parents[2]
    assert ".factory/*.new" in (root / ".gitignore").read_text(encoding="utf-8").splitlines()


# --- parked by the final review of plan 2i, closed in the clean-up (P2-S34) ----------------

@pytest.mark.parametrize("change", [
    {"files": [".qwen/a\nremoved   everything"]},
    {"setups": ["qwen\x1b[2Kcode"]},
    {"programs": [{"name": "tool\nremoved   x", "command": "echo", "sudo": False}]},
    {"git_hooks": {"known": True, "before": "hooks\n[core]"}},
])
def test_a_name_with_a_new_line_or_a_terminal_code_is_refused_and_never_quoted(change):
    data = {**json.loads(machine_record.to_text(Record())), **change}
    with pytest.raises(RecordError) as error:
        machine_record.from_text(json.dumps(data))
    assert "removed" not in str(error.value) and "\x1b" not in str(error.value)
