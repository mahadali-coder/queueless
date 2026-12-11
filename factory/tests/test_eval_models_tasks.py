"""The twenty comparison tasks in factory/evals/models/: their shape, that each check fails on the
starting files, how the writing tasks are scored by rules, and that nothing of ours is in them."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

import eval_models
import trial

FACTORY = Path(__file__).resolve().parents[1]
FOLDER = FACTORY / "evals" / "models"
TRIAL_IDS = {"add-function", "change-shared-function", "fix-failing-test", "read-test-run",
             "rename-setting"}


def sh(folder, check, *args):
    done = subprocess.run(["sh", str(check), *args], cwd=folder, capture_output=True, text=True,
                          check=False, timeout=120)
    return done.returncode, done.stdout.strip()


@pytest.fixture(scope="module")
def tasks():
    return eval_models.load_tasks(FOLDER)


def test_there_are_twenty_tasks_four_of_each_kind(tasks):
    assert len(tasks) == 20
    for kind in eval_models.KINDS:
        assert sum(task.kind == kind for task in tasks) == 4, kind
    assert {task.kind for task in tasks} == set(eval_models.KINDS)
    assert len({task.id for task in tasks}) == 20


def test_five_are_held_out_one_of_each_kind(tasks):
    held = [task for task in tasks if task.held_out]
    assert len(held) == 5
    assert sorted(task.kind for task in held) == sorted(eval_models.KINDS)


def test_the_five_trial_tasks_are_five_of_the_twenty(tasks):
    assert TRIAL_IDS <= {task.id for task in tasks}
    assert not any(task.held_out for task in tasks if task.id in TRIAL_IDS)
    for name in TRIAL_IDS:     # the same files and the same check as the trial's
        for part in ("check.sh", "start"):
            a, b = FACTORY / "evals" / "trial" / name / part, FOLDER / name / part
            if part == "check.sh":
                assert a.read_text() == b.read_text(), name
            else:
                assert {p.name: p.read_bytes() for p in a.iterdir()} == {
                    p.name: p.read_bytes() for p in b.iterdir()}, name


def test_every_check_fails_on_the_starting_files(tasks, tmp_path):
    for task in tasks:
        folder = tmp_path / task.id
        shutil.copytree(task.folder / "start", folder)
        code, _ = sh(folder, task.folder / "check.sh")
        assert code != 0, task.id


def test_load_tasks_refuses_a_task_whose_check_passes_on_its_starting_files(tmp_path):
    folder = tmp_path / "set"
    shutil.copytree(FOLDER / "unit-test-1", folder / "bad")
    (folder / "bad" / "check.sh").write_text("exit 0\n")
    with pytest.raises(trial.TrialError, match="check passes on the starting files"):
        eval_models.load_tasks(folder)


@pytest.mark.parametrize("held", ["yes", "", None])
def test_load_tasks_needs_held_out_to_be_true_or_false(tmp_path, held):
    folder = tmp_path / "set"
    shutil.copytree(FOLDER / "unit-test-1", folder / "bad")
    data = yaml.safe_load((folder / "bad" / "task.yaml").read_text())
    data["held_out"] = held
    (folder / "bad" / "task.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(eval_models.EvalError, match="held_out"):
        eval_models.load_tasks(folder)


def test_load_tasks_refuses_an_unknown_kind_and_a_repeated_id(tmp_path):
    folder = tmp_path / "set"
    shutil.copytree(FOLDER / "unit-test-1", folder / "a")
    shutil.copytree(FOLDER / "unit-test-1", folder / "b")
    with pytest.raises(eval_models.EvalError, match="twice"):
        eval_models.load_tasks(folder)
    (folder / "b" / "task.yaml").write_text(
        (folder / "b" / "task.yaml").read_text().replace("id: unit-test-1", "id: other")
        .replace("kind: unit-test", "kind: poem"))
    shutil.rmtree(folder / "a")
    with pytest.raises(eval_models.EvalError, match="kind"):
        eval_models.load_tasks(folder)


# --- the writing tasks, scored by rules ----------------------------------------------------------

def write_answer(tmp_path, task_id, text):
    folder = tmp_path / task_id
    shutil.copytree(FOLDER / task_id / "start", folder, dirs_exist_ok=True)
    (folder / "answer.txt").unlink(missing_ok=True)
    if text is not None:
        (folder / "answer.txt").write_text(text)
    return sh(folder, FOLDER / task_id / "check.sh")


GOOD_COMMIT = "Add free shipping for orders of 50 or more\n\nThe cost is 0 above the limit.\n"


def test_a_good_commit_message_passes(tmp_path):
    assert write_answer(tmp_path, "commit-message-1", GOOD_COMMIT)[0] == 0
    assert write_answer(tmp_path, "commit-message-1", "Make shipping free over 50")[0] == 0


@pytest.mark.parametrize("text, why", [
    (None, "missing"),
    ("", "empty"),
    ("Added free shipping.", "full stop"),
    ("add free shipping above fifty", "capital"),
    ("Fix", "characters"),
    ("Add free shipping for orders of fifty or more, and change much more than that at once",
     "characters"),
    ("Here is the commit message: Add free shipping", "introduction"),
    ("Add free shipping\nThe cost is 0 above the limit.", "second line"),
    ("Add `free` shipping for big orders", "markup"),
    ("Add **free** shipping for big orders", "markup"),
    ("# Add free shipping for big orders", "markup"),
    ("Change the order total rules a little", "what changed"),
    ("Add free shipping\n\n" + "More words about it. " * 30, "longer"),
])
def test_a_bad_commit_message_fails_for_its_reason(tmp_path, text, why):
    code, said = write_answer(tmp_path, "commit-message-1", text)
    assert code == 1 and why in said


GOOD_SUMMARY = ("The cache now expires its entries after 60 seconds, where before they stayed "
                "until a restart. A new function removes the expired entries. Users saw old "
                "prices for hours after a price change, and this ends that.")


def test_a_good_summary_passes(tmp_path):
    assert write_answer(tmp_path, "summary-1", GOOD_SUMMARY)[0] == 0


@pytest.mark.parametrize("text, why", [
    (None, "missing"),
    ("The cache expires entries. Good.", "words"),
    (GOOD_SUMMARY + " " + "More words follow here. " * 6, "sentences"),
    ("The cache now expires its entries after sixty seconds and before they stayed until a "
     "restart and users saw old prices for hours after a price change and that is why we did it",
     "sentences"),
    ("- " + GOOD_SUMMARY.replace(". ", ".\n- "), "markup or a list"),
    ("## Summary\n" + GOOD_SUMMARY, "markup"),
    ("Here is the summary. " + GOOD_SUMMARY, "introduction"),
    ("The store now keeps things for a short time only. Old things go away on their own, so "
     "nobody sees them for hours, and that was the aim of the change we made for the users.",
     "what the task asks"),
])
def test_a_bad_summary_fails_for_its_reason(tmp_path, text, why):
    code, said = write_answer(tmp_path, "summary-1", text)
    assert code == 1 and why in said


def test_the_unit_test_tasks_need_tests_that_notice_a_wrong_module(tmp_path):
    folder = tmp_path / "t"
    shutil.copytree(FOLDER / "unit-test-1" / "start", folder)
    check = FOLDER / "unit-test-1" / "check.sh"
    weak = (folder / "test_slugs.py").read_text().replace(
        "\n\nif __name__", '''
    def test_a(self):
        self.assertIsInstance(slugify("A b"), str)

    def test_b(self):
        self.assertIsInstance(slugify("x"), str)

    def test_c(self):
        self.assertIsInstance(slugify(""), str)

\nif __name__''')
    (folder / "test_slugs.py").write_text(weak)
    code, said = sh(folder, check)
    assert code == 1 and "do not notice change" in said
    strong = weak.replace('self.assertIsInstance(slugify("A b"), str)',
                          'self.assertEqual(slugify("A  b!"), "a-b")').replace(
        'self.assertIsInstance(slugify("x"), str)', 'self.assertEqual(slugify("x9"), "x9")')
    (folder / "test_slugs.py").write_text(strong)
    assert sh(folder, check)[0] == 0
    (folder / "test_slugs.py").write_text(strong.replace("    def test_c", "    def skipped"))
    code, said = sh(folder, check)
    assert code == 1 and "fewer than 3 new tests" in said


def test_the_unit_test_tasks_refuse_a_changed_module_or_a_removed_test(tmp_path):
    folder = tmp_path / "t"
    shutil.copytree(FOLDER / "unit-test-1" / "start", folder)
    check = FOLDER / "unit-test-1" / "check.sh"
    (folder / "slugs.py").write_text((folder / "slugs.py").read_text() + "\n# touched\n")
    assert "was changed" in sh(folder, check)[1]
    shutil.copy(FOLDER / "unit-test-1" / "start" / "slugs.py", folder / "slugs.py")
    (folder / "test_slugs.py").write_text("import unittest\n")
    assert "missing" in sh(folder, check)[1]


# --- nothing of ours in any task ------------------------------------------------------------------

FORBIDDEN = [r"https?://", r"[A-Za-z0-9._-]+@[A-Za-z0-9-]+\.", r"/home/", r"/Users/", r"/mnt/",
             r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
             r"(?i)\b(sk|ghp|xox[bp])[-_][A-Za-z0-9]{8,}",
             "(?i)" + "ele" + "vex", "(?i)" + "lu" + "na", r"(?i)\bqwen\b", r"(?i)gemma",
             r"(?i)litellm"]


def test_no_task_file_names_a_company_a_person_a_path_an_address_or_a_model():
    found = []
    for path in sorted(FOLDER.rglob("*")):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            found += [(path.relative_to(FOLDER).as_posix(), p) for p in FORBIDDEN
                      if re.search(p, text)]
    assert found == []


def test_the_task_text_is_ascii_plain_words(tasks):
    for task in tasks:
        assert task.instruction.isascii(), task.id
        assert 40 <= len(task.instruction) <= 900, task.id
