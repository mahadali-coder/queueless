"""make cross-check on a finished change. Every "tool" here is a stand-in: see review_helpers."""
import errno
import json
import os
import re
from pathlib import Path

import pytest

import cross_check
import reviewers
import second_report
import validate
import validators
from gate_helpers import git
from make_helpers import makefile_text
from review_helpers import (
    CHECKERS,
    LOCAL_ENV,
    MATERIAL,
    RULES,
    SPEC,
    Tool,
    answer,
    branch,
    events,
    failing,
    finding,
    make_factory,
    on_path,
    passing,
    settings,
    snapshot,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def factory(tmp_path):
    return make_factory(tmp_path)


@pytest.fixture
def project(repo):
    branch(repo)
    return repo


def cross(repo, tmp_path, capsys, factory, tool=None, gate=passing, which=on_path, environ=None,
          argv=(), **values):
    tool = tool if tool is not None else Tool()
    code = cross_check.main(["--root", str(repo), "--task", "t1", *argv],
                            config_file=settings(tmp_path, **values), gate=gate, start=tool,
                            which=which, environ=environ or {}, factory=factory)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def folder(repo):
    return repo / ".factory" / "reports" / "t1-validate"


def second(repo, checker):
    return json.loads((folder(repo) / "second" / f"{checker}.json").read_text())


def report(repo):
    return (repo / ".factory" / "reports" / "t1-validate.md").read_text()


def first_review(repo, capsys, **verdicts):
    """What /validate leaves behind: the prepared folder and one saved answer per checker."""
    assert validate.prepare(repo, {"BASE_REF": "main", "SPEC_DIR": "docs/specs"}, "t1", None, "",
                            passing, {}) == 0
    for checker in CHECKERS:
        data = {"validator": checker, "verdict": verdicts.get(checker, "PASS"), "findings": [],
                "dropped": 0, "problem": "", "valid": True}
        (folder(repo) / f"{checker}.json").write_text(json.dumps(data))
    capsys.readouterr()


# --- the settings: which reviewer, and whether it may run ---------------------------------

def test_with_no_reviewer_set_it_says_how_to_set_one_and_stops_with_1(project, tmp_path, capsys,
                                                                     factory):
    tool = Tool()
    code, out, err = cross(project, tmp_path, capsys, factory, tool, SECOND_REVIEWER="")
    assert code == 1 and tool.calls == []
    assert "SECOND_REVIEWER=<setup key>" in err and ".factory/config.env" in err
    assert "claude-code, qwen-code, claude-code-local, codex" in err    # the ones that can review
    assert not folder(project).exists()


@pytest.mark.parametrize("key, words", [("nonsense", "is not a setup"),
                                        ("opencode", "has no reviewer driver")])
def test_a_reviewer_that_is_no_setup_or_cannot_review_is_a_broken_setting(
        project, tmp_path, capsys, factory, key, words):
    tool = Tool()
    code, _, err = cross(project, tmp_path, capsys, factory, tool, SECOND_REVIEWER=key)
    assert code == 2 and tool.calls == [] and words in err


@pytest.mark.parametrize("values", [{"SECOND_REVIEWER_SECONDS": "soon"},
                                    {"SECOND_REVIEWER_SECONDS": "0"},
                                    {"SECOND_REVIEWER_MODEL": "--yolo"},
                                    {"SECOND_REVIEWER": "qwen-code",
                                     "SECOND_REVIEWER_MODEL": "marker-coding-model"}])
def test_a_broken_time_limit_or_model_setting_stops_with_2(project, tmp_path, capsys, factory,
                                                           values):
    tool = Tool()
    code, out, err = cross(project, tmp_path, capsys, factory, tool, **values)
    assert code == 2 and tool.calls == []
    assert "marker" not in out + err and "--yolo" not in out + err


def test_a_project_that_keeps_its_code_in_house_refuses_a_hosted_reviewer(project, tmp_path,
                                                                         capsys, factory):
    tool, gate_runs = Tool(), []

    def gate(root):
        gate_runs.append(root)
        return 0, ""

    code, _, err = cross(project, tmp_path, capsys, factory, tool, gate=gate,
                         CODE_MAY_LEAVE="no")
    assert code == 1
    assert "keeps its code on its own machines" in err and "CODE_MAY_LEAVE=no" in err
    assert "`codex`" in err and "hosted model" in err and "Nothing was sent" in err
    assert tool.calls == [] and gate_runs == []     # refused before anything started
    assert not folder(project).exists()


def test_a_project_that_keeps_its_code_in_house_may_name_a_local_reviewer(project, tmp_path,
                                                                         capsys, factory):
    tool = Tool()
    code, _, _ = cross(project, tmp_path, capsys, factory, tool, CODE_MAY_LEAVE="no",
                       SECOND_REVIEWER="qwen-code")
    assert code == 0 and tool.asked() == list(CHECKERS)


@pytest.mark.parametrize("value", ["yes", "", "NO?", "true"])
def test_only_the_word_no_keeps_code_in_house(project, tmp_path, capsys, factory, value):
    assert cross(project, tmp_path, capsys, factory, CODE_MAY_LEAVE=value)[0] == 0


def test_a_tool_that_is_not_installed_stops_with_1(project, tmp_path, capsys, factory):
    tool = Tool()
    code, _, err = cross(project, tmp_path, capsys, factory, tool, which=lambda name: None)
    assert code == 1 and tool.calls == []
    assert "`stand-in` is not installed" in err and "./install.sh --setup codex" in err


def test_a_reviewer_that_is_not_signed_in_stops_with_1_and_says_how(project, tmp_path, capsys,
                                                                    factory):
    tool = Tool(signed_in=False)
    code, _, err = cross(project, tmp_path, capsys, factory, tool)
    assert code == 1 and tool.calls == []
    assert "The stand-in is not signed in." in err and "stand-in login" in err


def test_a_driver_that_is_not_there_stops_with_1(project, tmp_path, capsys, factory):
    (factory / "factory" / "ai-tools" / "codex" / "cx_review.py").unlink()
    code, _, err = cross(project, tmp_path, capsys, factory)
    assert code == 1 and "factory/ai-tools/codex/cx_review.py" in err


# --- before anything is sent ------------------------------------------------------------------

def test_a_failing_gate_stops_with_1_and_no_checker_is_asked(project, tmp_path, capsys, factory):
    tool = Tool()
    code, _, err = cross(project, tmp_path, capsys, factory, tool, gate=failing)
    assert code == 1 and tool.calls == []
    assert "the gate failed" in err and "broken-thing" in err and "make check" in err
    assert not (folder(project) / "second").exists()


def test_nothing_changed_stops_with_1(repo, tmp_path, capsys, factory):
    branch(repo)
    git(repo, "checkout", "-q", "a.txt")
    tool = Tool()
    code, _, err = cross(repo, tmp_path, capsys, factory, tool)
    assert code == 1 and tool.calls == [] and "Nothing to review" in err


def test_a_spec_path_that_does_not_exist_is_a_wrong_argument(project, tmp_path, capsys, factory):
    tool = Tool()
    code, _, err = cross(project, tmp_path, capsys, factory, tool,
                         argv=["--spec", "docs/specs/nope.md"])
    assert code == 2 and tool.calls == [] and "spec not found" in err


# --- what the reviewer gets -------------------------------------------------------------------

def test_each_checker_gets_its_unchanged_prompt_and_the_material_in_a_folder_of_its_own(
        project, tmp_path, capsys, factory):
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    assert tool.asked() == list(CHECKERS)
    prompts = {p.name: p.body for p in validators.load_all(ROOT / "factory" / "validators")}
    for call in tool.calls:
        name = call["checker"]
        assert call["prompt"] == (prompts[name].rstrip() + "\n\n"
                                  + cross_check.in_copy(cross_check.MESSAGES[name]) + "\n")
        assert 'API_KEY = "abc"' in call["files"]["change.diff"]
        assert not call["work"].exists()                    # the folder is gone afterwards
        assert project not in (call["work"], *call["work"].parents)
        assert call["limit"] == cross_check.TIME_LIMIT
    files = {call["checker"]: sorted(call["files"]) for call in tool.calls}
    assert files == {"spec": ["change.diff", "spec.md", "specs.md"],
                     "security": ["change.diff", "spec.md"], "test": ["change.diff", "spec.md"],
                     "architecture": ["change.diff", "rules.md"],
                     "docs": ["change.diff", "docs.md"]}
    assert "It works." in tool.calls[0]["files"]["spec.md"]
    assert "imports `secrets`" in tool.calls[3]["files"]["rules.md"]


def test_the_sentence_names_the_material_in_its_folder_and_says_what_to_judge(
        project, tmp_path, capsys, factory):
    assert MATERIAL == cross_check.MATERIAL
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    said = {call["checker"]: call["prompt"].rstrip().splitlines()[-1] for call in tool.calls}
    more = ("This folder is a copy of the repository: you may read its other files to "
            "understand the change, but judge only the change.")
    assert said["spec"] == ("Read `second-review-material/spec.md`, "
                            "`second-review-material/specs.md` if it exists, and "
                            "`second-review-material/change.diff`. Check the change against "
                            f"the spec. {more}")
    assert said["docs"] == ("Read `second-review-material/docs.md` and "
                            "`second-review-material/change.diff`. Check the change against "
                            f"the docs. {more}")
    assert said["architecture"] == ("Read `second-review-material/rules.md` and "
                                    "`second-review-material/change.diff`. Check the change "
                                    f"against the rules. {more}")
    for sentence in said.values():
        assert sentence.endswith(more) and "`change.diff`" not in sentence
        assert "`spec.md`" not in sentence and "`rules.md`" not in sentence


# --- the folder the reviewer starts in: a clean copy of the repository ------------------------

def test_the_reviewer_starts_in_a_copy_that_holds_the_tracked_files_as_they_are_on_disk(
        project, tmp_path, capsys, factory):
    (project / "docs" / "specs" / "a.md").write_text(SPEC + "- [ ] Not committed yet.\n")
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    for call in tool.calls:
        assert call["copy"] == {
            ".gitignore": ".factory/\n.env\n",
            "a.txt": 'API_KEY = "abc"\n',                   # changed, and not committed
            "docs/guides/architecture-rules.md": RULES,
            "docs/specs/a.md": SPEC + "- [ ] Not committed yet.\n",
            "progress/step-index.txt": "P1-S1\n"}, call["checker"]
        assert call["top"] == [".gitignore", "a.txt", "docs", "progress", MATERIAL]


def test_a_file_git_ignores_a_file_git_does_not_track_and_the_git_folder_are_not_in_the_copy(
        project, tmp_path, capsys, factory):
    (project / ".env").write_text("SERVICE_TOKEN=marker-ignored-value\n")
    (project / ".factory" / "log").mkdir(parents=True)
    (project / ".factory" / "local.env").write_text(LOCAL_ENV)
    (project / ".factory" / "machine.json").write_text('{"setup": "marker-machine"}\n')
    (project / "notes.txt").write_text("marker-untracked-words\n")
    (project / "docs" / "draft.md").write_text("marker-untracked-words\n")
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    for call in tool.calls:
        assert not {".env", ".factory", ".git", "notes.txt"} & set(call["top"])
        assert "docs/draft.md" not in call["copy"]
        assert "marker" not in "".join(call["copy"].values())
        assert not call["links"]


def test_a_tracked_file_that_was_deleted_is_not_in_the_copy(project, tmp_path, capsys, factory):
    (project / "progress" / "step-index.txt").unlink()
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    assert "progress/step-index.txt" not in tool.calls[0]["copy"]
    assert "a.txt" in tool.calls[0]["copy"]


def test_the_repository_is_byte_for_byte_the_same_after_a_run_and_the_copy_is_gone(
        project, tmp_path, capsys, factory):
    (project / ".env").write_text("SERVICE_TOKEN=marker-ignored-value\n")
    ours = (".factory/reports", ".factory/log")         # what a review writes down itself
    before = snapshot(project, *ours)
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    assert snapshot(project, *ours) == before and ".git/HEAD" in before
    assert all(not call["work"].exists() and not call["work"].parent.exists()
               for call in tool.calls)


def test_one_copy_is_made_for_a_run_and_not_one_for_each_checker(project, tmp_path, capsys,
                                                                 factory):
    tool = Tool(spec=["broken", answer("spec")])        # asked twice: still the same copy
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    assert len(tool.calls) == 6 and len({call["work"] for call in tool.calls}) == 1


class Scribbler(Tool):
    """A tool that leaves files behind: beside the folder it starts in, and in the folder of
    the material."""

    def __call__(self, argv, cwd, env, limit):
        done = super().__call__(argv, cwd, env, limit)
        if self.calls and Path(cwd) == self.calls[-1]["work"]:
            assert sorted(os.listdir(Path(cwd).parent)) == [Path(cwd).name]
            (Path(cwd).parent / "answer.txt").write_text("the answer to the question before")
            (Path(cwd) / MATERIAL / "left-over.md").write_text("of the question before")
        return done


def test_nothing_of_one_question_is_left_for_the_next(project, tmp_path, capsys, factory):
    tool = Scribbler()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    assert tool.asked() == list(CHECKERS)
    assert all("left-over.md" not in call["files"] for call in tool.calls)


def test_the_copy_is_gone_after_a_reviewer_that_does_not_end_in_time(project, tmp_path, capsys,
                                                                     factory):
    late = reviewers.Done(None, "", "")
    tool = Tool(**{name: [late] for name in CHECKERS})
    before = snapshot(project, ".factory/reports", ".factory/log")
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 1
    assert len(tool.calls) == 5 and "a.txt" in tool.calls[0]["copy"]
    assert not tool.calls[0]["work"].parent.exists()
    assert snapshot(project, ".factory/reports", ".factory/log") == before


class Crashing(Tool):
    def __call__(self, argv, cwd, env, limit):
        done = super().__call__(argv, cwd, env, limit)
        if self.calls:
            raise RuntimeError("the run fails here")
        return done


def test_the_copy_is_gone_after_a_run_that_fails(project, tmp_path, capsys, factory):
    tool = Crashing()
    with pytest.raises(RuntimeError, match="the run fails here"):
        cross(project, tmp_path, capsys, factory, tool)
    assert len(tool.calls) == 1 and "a.txt" in tool.calls[0]["copy"]
    assert not tool.calls[0]["work"].parent.exists()


def test_a_tracked_link_that_points_out_of_the_repository_is_not_followed(project, tmp_path,
                                                                         capsys, factory):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("marker-outside-words\n")
    (project / "link-to-a-file").symlink_to(outside / "private.txt")
    (project / "link-to-a-folder").symlink_to(outside, target_is_directory=True)
    (project / "link-with-dots").symlink_to("../outside/private.txt")
    (project / "link-inside").symlink_to("a.txt")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "Links", "-m", "Step: P1-S1")
    (project / "a.txt").write_text('API_KEY = "abcd"\n')
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    for call in tool.calls:
        assert call["links"] == {"link-inside": "a.txt"}        # a link, not a second file
        assert not [name for name in call["top"] if name.startswith("link-") and
                    name != "link-inside"]
        assert "marker" not in "".join(call["copy"].values())


def test_a_tracked_folder_that_became_a_link_out_of_the_repository_is_not_read_through(
        project, tmp_path, capsys, factory):
    outside = tmp_path / "outside"
    (outside / "specs").mkdir(parents=True)
    (outside / "guides").mkdir()
    (outside / "guides" / "architecture-rules.md").write_text("marker-outside-words\n")
    (project / "docs" / "guides" / "architecture-rules.md").unlink()
    (project / "docs" / "guides").rmdir()
    (project / "docs" / "guides").symlink_to(outside / "guides", target_is_directory=True)
    tool = Tool()
    code, _, _ = cross(project, tmp_path, capsys, factory, tool,
                       ARCHITECTURE_RULES="docs/no-rules.md")
    assert code == 0 and tool.calls
    for call in tool.calls:
        assert "docs/guides/architecture-rules.md" not in call["copy"]
        assert "marker" not in "".join(call["copy"].values()) and not call["links"]


def no_copy(project, tmp_path, capsys, factory):
    """A run in which the copy cannot be made: what it says, and that nothing started."""
    tool = Tool()
    code, out, err = cross(project, tmp_path, capsys, factory, tool)
    assert code == 1 and tool.calls == []
    assert err.count("\n") == 1 and "Nothing was sent and no tool was started." in err
    assert "clean copy of the repository" in err
    assert not (folder(project) / "second").exists()
    assert "the second reviewer is" not in out
    return err


def test_when_git_cannot_list_the_tracked_files_it_stops_with_1_and_no_tool_is_started(
        project, tmp_path, capsys, factory, monkeypatch):
    real = cross_check.subprocess.run

    def run(argv, **more):
        if "ls-files" in argv:
            return cross_check.subprocess.CompletedProcess(argv, 128, b"", b"fatal: broken")
        return real(argv, **more)

    monkeypatch.setattr(cross_check.subprocess, "run", run)
    assert "git could not list the tracked files" in no_copy(project, tmp_path, capsys, factory)


def test_when_the_disk_is_full_it_stops_with_1_and_no_tool_is_started(
        project, tmp_path, capsys, factory, monkeypatch):
    def full(*args, **more):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(cross_check.shutil, "copy2", full)
    assert "(No space left on device)" in no_copy(project, tmp_path, capsys, factory)


def test_when_no_folder_for_the_copy_can_be_made_it_stops_with_1_and_no_tool_is_started(
        project, tmp_path, capsys, factory, monkeypatch):
    def full(*args, **more):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(cross_check.tempfile, "mkdtemp", full)
    assert "(No space left on device)" in no_copy(project, tmp_path, capsys, factory)


def test_a_repository_that_has_a_folder_with_the_name_of_the_material_is_refused(
        project, tmp_path, capsys, factory):
    (project / MATERIAL).mkdir()
    (project / MATERIAL / "change.diff").write_text("a file of the project\n")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "A name of ours", "-m", "Step: P1-S1")
    (project / "a.txt").write_text('API_KEY = "abcd"\n')
    assert f"`{MATERIAL}`" in no_copy(project, tmp_path, capsys, factory)


def test_the_sentences_are_the_ones_validate_gives_its_checkers():
    text = (ROOT / "factory" / "validators" / "validate.md").read_text()
    for name, sentence in cross_check.MESSAGES.items():
        theirs = re.search(rf'- {name}: "(.+)"', text).group(1)
        theirs = theirs.replace("<folder>/", "").replace("the rules file named after `rules:`",
                                                         "`rules.md`")
        assert sentence == theirs, name


def test_the_time_limit_of_the_project_is_the_one_the_tool_gets(project, tmp_path, capsys,
                                                               factory):
    tool = Tool()
    assert cross(project, tmp_path, capsys, factory, tool, SECOND_REVIEWER_SECONDS="45")[0] == 0
    assert {call["limit"] for call in tool.calls} == {45.0}


def test_a_very_large_change_goes_in_a_file_and_never_in_the_command(project, tmp_path, capsys,
                                                                    factory):
    (project / "a.txt").write_text("".join(f"line {n} of a long file\n" for n in range(9000)))
    tool = Tool()
    code, out, _ = cross(project, tmp_path, capsys, factory, tool)
    assert code == 0
    assert max(len(" ".join(call["argv"])) for call in tool.calls) < 8000
    assert all(call["files"]["change.diff"].count("\n") > 9000 for call in tool.calls)
    assert "lines long" in out and "may not read all of it" in out


def test_a_repository_folder_with_a_space_in_its_name_works(tmp_path, capsys, factory, repo):
    spaced = tmp_path / "my project" / "the repo"
    spaced.parent.mkdir()
    repo.rename(spaced)
    branch(spaced)
    tool = Tool()
    code, _, _ = cross(spaced, tmp_path, capsys, factory, tool)
    assert code == 0 and tool.asked() == list(CHECKERS)
    assert all(call["copy"]["a.txt"] == 'API_KEY = "abc"\n' for call in tool.calls)
    assert (spaced / ".factory" / "reports" / "t1-validate" / "second" / "spec.json").is_file()


def test_with_no_spec_the_spec_checker_is_not_asked(repo, tmp_path, capsys, factory):
    git(repo, "checkout", "-q", "-b", "feature/login")
    (repo / "a.txt").write_text("changed\n")
    tool = Tool()
    assert cross(repo, tmp_path, capsys, factory, tool)[0] == 0
    assert "spec" not in tool.asked()
    assert second(repo, "spec")["problem"] == "no spec"


def test_with_an_empty_rules_setting_the_architecture_checker_is_not_asked(
        project, tmp_path, capsys, factory):
    tool = Tool()
    code, _, _ = cross(project, tmp_path, capsys, factory, tool, ARCHITECTURE_RULES="")
    assert code == 0 and tool.asked() == ["spec", "security", "test", "docs"]
    saved = second(project, "architecture")
    assert (saved["verdict"], saved["problem"], saved["valid"]) == ("WARN", "no rules file", True)
    assert [item["issue"] for item in saved["findings"]] == ["no architecture rules"]


def test_a_named_rules_file_that_is_missing_did_not_run_and_is_not_valid(
        project, tmp_path, capsys, factory):
    """Review of #281, point 3: only an empty setting means "no rules"."""
    tool = Tool()
    code, _, _ = cross(project, tmp_path, capsys, factory, tool,
                       ARCHITECTURE_RULES="docs/guides/no-such-rules.md")
    assert code == 0 and tool.asked() == ["spec", "security", "test", "docs"]
    saved = second(project, "architecture")
    assert saved["verdict"] == "WARN" and saved["valid"] is False
    assert "docs/guides/no-such-rules.md" in saved["problem"]
    assert "does not exist" in saved["problem"]


# --- the answers ------------------------------------------------------------------------------

def test_the_answers_are_saved_and_the_exit_code_is_0_whatever_the_verdicts(project, tmp_path,
                                                                           capsys, factory):
    tool = Tool(**{name: [answer(name, "FAIL", [finding()])] for name in CHECKERS})
    code, out, _ = cross(project, tmp_path, capsys, factory, tool)
    assert code == 0
    for name in CHECKERS:
        saved = second(project, name)
        assert (saved["verdict"], saved["valid"], len(saved["findings"])) == ("FAIL", True, 1)
    assert "FAIL" in out


def test_an_answer_with_text_around_the_json_or_in_a_code_fence_is_read_as_it_is(
        project, tmp_path, capsys, factory):
    good = answer("spec", "WARN", [finding("extra behaviour", severity="low")])
    fenced = answer("test", "FAIL", [finding("no test")])
    tool = Tool(spec=[f"Here is my review.\n\n{good}\n\nI hope this helps."],
                test=[f"```json\n{fenced}\n```\n"])
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    assert tool.asked().count("spec") == 1 and tool.asked().count("test") == 1   # no second try
    assert second(project, "spec")["findings"][0]["issue"] == "extra behaviour"
    assert second(project, "test")["verdict"] == "FAIL"


def test_a_broken_answer_is_asked_for_once_more_and_then_recorded_as_no_usable_answer(
        project, tmp_path, capsys, factory):
    tool = Tool(spec=["I think the change is fine.", answer("spec", "WARN")],
                security=["no json here", '{"validator": "security", "verdict": "MAYBE"}',
                          answer("security", "FAIL", [finding()])])
    code, out, _ = cross(project, tmp_path, capsys, factory, tool)
    assert code == 0
    assert tool.asked() == ["spec", "spec", "security", "security", "test", "architecture",
                            "docs"]
    assert second(project, "spec")["verdict"] == "WARN" and second(project, "spec")["valid"]
    saved = second(project, "security")
    assert saved["valid"] is False and saved["findings"] == []       # nothing is guessed
    assert saved["problem"].startswith("no usable answer: ")
    assert "no usable answer" in out


def test_a_reviewer_that_hangs_is_stopped_and_that_checker_is_not_asked_again(
        project, tmp_path, capsys, factory):
    tool = Tool(spec=[reviewers.Done(None, "half an ans", "")])
    code, out, _ = cross(project, tmp_path, capsys, factory, tool, SECOND_REVIEWER_SECONDS="7")
    assert code == 0
    assert tool.asked() == list(CHECKERS)                # once for spec; the others still run
    saved = second(project, "spec")
    assert saved["valid"] is False
    assert saved["problem"] == "no usable answer: no answer within 7 seconds"


def test_a_tool_that_ends_with_an_error_has_given_no_answer(project, tmp_path, capsys, factory):
    printed = answer("test", "FAIL", [finding()])
    tool = Tool(test=[reviewers.Done(1, printed, "something broke"),
                      reviewers.Done(1, printed, "something broke")])
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    saved = second(project, "test")
    assert saved["valid"] is False and saved["problem"].endswith("the tool gave no answer")


def test_a_reviewer_that_answers_nothing_at_all_stops_with_1_and_leaves_the_report_alone(
        project, tmp_path, capsys, factory):
    first_review(project, capsys)
    assert validate.report(project, "t1", {}) == 0
    before = report(project)
    dead = [reviewers.Done(1, "", "not signed in"), reviewers.Done(1, "", "not signed in")]
    tool = Tool(**{name: list(dead) for name in CHECKERS})
    code, _, err = cross(project, tmp_path, capsys, factory, tool)
    assert code == 1
    assert "gave no answer for any checker" in err and "stand-in login" in err
    assert report(project) == before and not (folder(project) / "second").exists()
    assert (folder(project) / "spec.json").is_file()                # the first review stays


def test_a_security_finding_that_quotes_nothing_from_the_change_is_dropped(project, tmp_path,
                                                                          capsys, factory):
    made_up = finding("made up", evidence="rm -rf /")
    tool = Tool(security=[answer("security", "FAIL", [finding(), made_up])])
    assert cross(project, tmp_path, capsys, factory, tool)[0] == 0
    saved = second(project, "security")
    assert [item["issue"] for item in saved["findings"]] == ["a key in the code"]
    assert saved["dropped"] == 1


# --- what is written down ----------------------------------------------------------------------

def test_one_event_per_checker_names_the_setup_and_holds_no_text(project, tmp_path, capsys,
                                                                 factory):
    tool = Tool(security=[answer("security", "FAIL", [finding("SECRET-ISSUE-TEXT")])],
                spec=["broken", "broken"])
    assert cross(project, tmp_path, capsys, factory, tool,
                 SECOND_REVIEWER_MODEL="some-model")[0] == 0
    found = events(project)
    assert [event["data"]["checker"] for event in found] == list(CHECKERS)
    assert found[1]["data"] == {"kind": "change", "setup": "codex", "checker": "security",
                                "verdict": "FAIL", "high": 1, "medium": 0, "low": 0,
                                "dropped": 0, "valid": True, "tries": 1}
    assert found[0]["data"]["valid"] is False and found[0]["data"]["tries"] == 2
    log = (project / ".factory" / "log" / "events.jsonl").read_text()
    assert "SECRET-ISSUE-TEXT" not in log and "API_KEY" not in log and "some-model" not in log
    assert "You are the" not in log                         # no prompt text


def test_a_local_reviewer_is_named_by_its_setup_key_only(project, tmp_path, capsys, factory):
    (project / ".factory").mkdir(exist_ok=True)
    (project / ".factory" / "local.env").write_text(LOCAL_ENV + "LOCAL_FAST_FAMILY=family-b\n")
    tool = Tool()
    code, out, err = cross(project, tmp_path, capsys, factory, tool, SECOND_REVIEWER="qwen-code",
                           SECOND_REVIEWER_MODEL="fast")
    assert code == 0 and "`qwen-code`" in out
    everything = (out + err + report(project) + (folder(project) / "second" / "input.json")
                  .read_text() + (project / ".factory" / "log" / "events.jsonl").read_text())
    assert "marker" not in everything
    assert "family-b" not in out + err + report(project)        # the family is only compared
    assert "Qwen Code, local fast model (`qwen-code`)" in report(project)


# --- beside the first review -------------------------------------------------------------------

def test_the_first_review_stays_and_the_second_stands_beside_it(project, tmp_path, capsys,
                                                               factory):
    first_review(project, capsys, test="WARN")
    kept = {path.name: path.read_bytes() for path in folder(project).iterdir() if path.is_file()}
    tool = Tool(architecture=[answer("architecture", "FAIL", [finding("rule 1 is broken")])])
    code, out, _ = cross(project, tmp_path, capsys, factory, tool)
    assert code == 0
    assert kept == {path.name: path.read_bytes() for path in folder(project).iterdir()
                    if path.is_file()}
    info = json.loads((folder(project) / "second" / "input.json").read_text())
    assert info["first"] == "fresh" and info["first_seat"]["setup"] == "claude-code"
    assert info["seat"]["setup"] == "codex"
    text = report(project)
    assert "| test | WARN |" in text                            # the first reviewer's table
    assert "## Second reviewer" in text and "rule 1 is broken" in text
    assert "Codex, frontier model (`codex`)" in text and reviewers.DIFFERENT in text
    assert out.splitlines()[-1].startswith("second reviewer `codex`")


def test_without_a_first_review_the_report_holds_the_second_alone_and_says_so(
        project, tmp_path, capsys, factory):
    code, out, _ = cross(project, tmp_path, capsys, factory)
    assert code == 0
    info = json.loads((folder(project) / "second" / "input.json").read_text())
    assert info["first"] == "missing" and info["first_seat"] is None
    text = report(project)
    assert "`/validate` has not run for this change" in text
    assert "holds the second reviewer alone" in text and "## Second reviewer" in text
    assert reviewers.DIFFERENT not in text                  # there is nothing to compare with
    assert "\ncross-check t1: the second reviewer alone (`codex`). Advice only" in out


def test_a_first_review_made_for_another_change_is_not_set_beside_the_second(
        project, tmp_path, capsys, factory):
    first_review(project, capsys, security="FAIL")
    (project / "a.txt").write_text('API_KEY = "abc"\nmore = 1\n')    # the change moved on
    code, _, _ = cross(project, tmp_path, capsys, factory)
    assert code == 0
    assert json.loads((folder(project) / "second" / "input.json").read_text())["first"] == "stale"
    text = report(project)
    assert "was made for another change" in text and "Run `/validate`" in text
    assert "| security | FAIL |" not in text
    assert (folder(project) / "security.json").is_file()        # not ours to remove


def test_a_commit_of_the_same_change_does_not_make_the_first_review_stale(project, tmp_path,
                                                                        capsys, factory):
    first_review(project, capsys)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "The change", "-m", "Step: P1-S1")
    assert cross(project, tmp_path, capsys, factory)[0] == 0
    assert json.loads((folder(project) / "second" / "input.json").read_text())["first"] == "fresh"


def test_a_second_run_replaces_the_second_review_of_the_run_before(project, tmp_path, capsys,
                                                                  factory):
    cross(project, tmp_path, capsys, factory,
          Tool(test=[answer("test", "FAIL", [finding("OLD-FINDING")])]))
    (folder(project) / "second" / "left-over.txt").write_text("old")
    assert cross(project, tmp_path, capsys, factory)[0] == 0
    assert not (folder(project) / "second" / "left-over.txt").exists()
    assert "OLD-FINDING" not in report(project) and second(project, "test")["verdict"] == "PASS"


def test_a_new_validate_removes_the_second_review_and_reports_the_first_alone(
        project, tmp_path, capsys, factory):
    cross(project, tmp_path, capsys, factory,
          Tool(test=[answer("test", "FAIL", [finding("SECOND-ONLY-FINDING")])]))
    first_review(project, capsys)
    assert not (folder(project) / "second").exists()
    assert validate.report(project, "t1", {}) == 0
    assert len(capsys.readouterr().out.splitlines()) == 6
    assert "Second reviewer" not in report(project)
    assert "SECOND-ONLY-FINDING" not in report(project)


# --- a review that did not end ------------------------------------------------------------------

class CtrlC(Tool):
    """Ends the run with Ctrl-C at the third question."""

    def __call__(self, argv, cwd, env, limit):
        if argv[:2] == ["stand-in", "--read-only"] and len(self.calls) == 2:
            raise KeyboardInterrupt
        return super().__call__(argv, cwd, env, limit)


def test_a_second_review_that_was_stopped_is_marked_and_the_next_report_says_so(
        project, tmp_path, capsys, factory):
    first_review(project, capsys)
    with pytest.raises(KeyboardInterrupt):
        cross(project, tmp_path, capsys, factory, CtrlC())
    info = json.loads((folder(project) / "second" / "input.json").read_text())
    assert info["finished"] is False and info["answered"] == 2
    assert sorted(path.stem for path in (folder(project) / "second").glob("*.json")
                  if path.stem != "input") == ["security", "spec"]
    assert validate.report(project, "t1", {}) == 0
    out = capsys.readouterr().out
    text = report(project)
    assert "not finished" in text and "2 of 5 checkers answered" in text
    assert "not finished" in out and "2 of 5 checkers answered" in out


def test_a_stopped_second_review_alone_is_marked_too(project, tmp_path, capsys, factory):
    with pytest.raises(KeyboardInterrupt):
        cross(project, tmp_path, capsys, factory, CtrlC())
    capsys.readouterr()
    assert second_report.write(project, "t1", {}) == 0
    assert "not finished" in capsys.readouterr().out
    assert "not finished" in report(project) and "2 of 5 checkers answered" in report(project)


def test_a_finished_second_review_is_marked_finished_and_reads_as_before(
        project, tmp_path, capsys, factory):
    first_review(project, capsys)
    assert cross(project, tmp_path, capsys, factory)[0] == 0
    info = json.loads((folder(project) / "second" / "input.json").read_text())
    assert info["finished"] is True and info["answered"] == 5
    assert "not finished" not in report(project)


def test_a_new_run_after_a_stopped_one_replaces_it(project, tmp_path, capsys, factory):
    with pytest.raises(KeyboardInterrupt):
        cross(project, tmp_path, capsys, factory, CtrlC())
    assert cross(project, tmp_path, capsys, factory)[0] == 0
    assert "not finished" not in report(project)


# --- on request only ---------------------------------------------------------------------------

def test_make_cross_check_exists_and_nothing_starts_it_by_itself():
    makefile = makefile_text()
    assert re.search(r'^cross-check:\n\t@.*cross_check\.py \$\(if \$\(FILE\),--file "\$\$FILE"\)',
                     makefile, re.MULTILINE)
    assert re.search(r"^\.PHONY:.* cross-check\b", makefile, re.MULTILINE)
    assert makefile.count("cross_check.py") == 1            # no other target runs it
    workflows = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    hooks = sorted(path for path in (ROOT / ".githooks").iterdir() if path.is_file())
    others = [ROOT / "factory" / "scripts" / "check.py",
              ROOT / "factory" / "validators" / "validate.md",
              ROOT / "factory" / "ai-tools" / "claude-code" / "cc_generate.py"]
    assert workflows and hooks
    for path in (*workflows, *hooks, *others):
        text = path.read_text()
        assert "cross_check" not in text and "make cross-check" not in text, path.name


def test_the_settings_file_names_the_three_settings_and_a_project_may_switch_them_on():
    # A project that uses a second reviewer sets these lines, and the gate runs before every
    # cross-check: a test that wanted them as comments made the command impossible to run.
    text = (ROOT / ".factory" / "config.env").read_text()
    for name in ("SECOND_REVIEWER", "SECOND_REVIEWER_MODEL", "CODE_MAY_LEAVE"):
        assert re.search(rf"^(# )?{name}=", text, re.MULTILINE), name


# --- #150 re-review: nothing is removed or written through a link -------------------------

def test_a_linked_task_folder_is_refused_and_nothing_there_is_removed(project, tmp_path, capsys,
                                                                       factory):
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "second").mkdir(parents=True)
    (elsewhere / "second" / "keep.txt").write_text("keep\n")
    folder(project).parent.mkdir(parents=True)
    folder(project).symlink_to(elsewhere)
    code, _, err = cross(project, tmp_path, capsys, factory)
    assert code == 2 and "link" in err
    assert (elsewhere / "second" / "keep.txt").read_text() == "keep\n"


def test_the_report_alone_is_never_written_through_a_link(project, tmp_path, capsys, factory):
    hook = project / ".githooks" / "pre-push"
    hook.parent.mkdir()
    hook.write_text("#!/bin/sh\n")
    (project / ".factory" / "reports").mkdir(parents=True)
    (project / ".factory" / "reports" / "t1-validate.md").symlink_to(hook)
    code, _, err = cross(project, tmp_path, capsys, factory)
    assert code == 2 and "link" in err
    assert hook.read_text() == "#!/bin/sh\n"


def test_the_report_alone_is_never_written_into_a_hard_link(project, tmp_path, capsys, factory):
    hook = project / ".githooks" / "pre-push"
    hook.parent.mkdir()
    hook.write_text("#!/bin/sh\n")
    (project / ".factory" / "reports").mkdir(parents=True)
    os.link(hook, project / ".factory" / "reports" / "t1-validate.md")
    code, _, _ = cross(project, tmp_path, capsys, factory)
    assert code == 0
    assert hook.read_text() == "#!/bin/sh\n"
    assert "## Second reviewer" in report(project)
