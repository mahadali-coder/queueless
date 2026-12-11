import json

import compat_core
import compat_scorecard

SETUP = {"key": "other", "tool": "Other Tool", "model": "local model", "data_stays": True,
         "wired": "guard", "compat": "other/x.py"}
RESULT = {"tool": "other", "version": "Other Tool 1.0", "result": "passed", "date": "2026-10-08",
          "checks": [{"what": "a", "result": "pass"}, {"what": "b", "result": "pass"},
                     {"what": "c", "result": "not offered"}]}


def test_a_saved_result_becomes_a_row_with_counts():
    assert compat_scorecard.row(SETUP, RESULT) == [
        "`other`", "Other Tool 1.0", "local model", "yes", "passed", "2", "1", "0", "0",
        "2026-10-08"]


def test_a_setup_that_was_never_run_says_so():
    assert compat_scorecard.row(SETUP, None) == [
        "`other`", "Other Tool", "local model", "yes", "not run", "-", "-", "-", "-", "-"]


def test_main_prints_the_table_and_saves_it(tmp_path, capsys):
    (tmp_path / "factory" / "ai-tools").mkdir(parents=True)
    (tmp_path / compat_scorecard.FILE).write_text(
        "setups:\n- {key: other, tool: Other Tool, model: local model, data_stays: true, "
        "wired: guard, compat: other/x.py, needs: other, family: local, reviews: false}\n"
        "ways: {}\n", encoding="utf-8")
    target = tmp_path / compat_core.result_file("other")
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(RESULT), encoding="utf-8")
    assert compat_scorecard.main([], root=tmp_path) == 0
    saved = (tmp_path / compat_scorecard.OUTPUT).read_text(encoding="utf-8")
    assert ("| `other` | Other Tool 1.0 | local model | yes | passed | 2 | 1 | 0 | 0 "
            "| 2026-10-08 |") in saved
    assert saved in capsys.readouterr().out


def make_root(tmp_path, yaml_text):
    (tmp_path / "factory" / "ai-tools").mkdir(parents=True)
    (tmp_path / compat_scorecard.FILE).write_text(yaml_text, encoding="utf-8")
    return tmp_path


def test_the_note_says_what_a_row_is(tmp_path):
    root = make_root(tmp_path, "setups: []\nways: {}\n")
    assert ("Each row is the last saved run of that setup. Some setups were run more than once. "
            "Not a pass rate.") in compat_scorecard.table(root)


def test_a_data_stays_value_that_was_not_checked_is_not_printed_as_yes():
    setup = {**SETUP, "data_stays": "not-verified"}
    assert compat_scorecard.row(setup, None)[3] == "meant to (not verified)"


def test_a_malformed_setups_file_gives_one_line_and_exit_2(tmp_path, capsys):
    root = make_root(tmp_path, "setups: [\n  - {key: other\n")
    assert compat_scorecard.main([], root=root) == 2
    err = capsys.readouterr().err
    assert err.startswith("compat-scorecard:") and "Traceback" not in err
    assert len(err.strip().splitlines()) == 1


def test_a_setup_that_lacks_a_field_gives_one_line_and_exit_2(tmp_path, capsys):
    root = make_root(tmp_path, "setups:\n- {key: other, tool: Other Tool}\nways: {}\n")
    assert compat_scorecard.main([], root=root) == 2
    err = capsys.readouterr().err
    assert "lacks the field model" in err and "Traceback" not in err


def test_a_result_file_that_cannot_be_read_is_unreadable_not_not_run(tmp_path):
    root = make_root(tmp_path, "setups:\n- {key: other, tool: Other Tool, model: local model, "
                     "data_stays: false, wired: guard, compat: other/x.py, needs: other, "
                     "family: local, reviews: false}\nways: {}\n")
    target = root / compat_core.result_file("other")
    target.parent.mkdir(parents=True)
    target.write_text("{not json", encoding="utf-8")
    assert "| unreadable | - |" in compat_scorecard.table(root)


def test_a_failed_save_says_so_and_exits_non_zero(tmp_path, capsys):
    root = make_root(tmp_path, "setups: []\nways: {}\n")
    (root / ".factory").write_text("a file where a folder should be", encoding="utf-8")
    assert compat_scorecard.main([], root=root) == 2
    assert "could not save" in capsys.readouterr().err


def test_a_setup_with_no_smoke_test_says_so_and_is_not_shown_as_not_run():
    setup = {**SETUP, "compat": compat_scorecard.NO_SMOKE_TEST}
    assert compat_scorecard.row(setup, None)[4:] == ["no smoke test", "-", "-", "-", "-", "-"]
