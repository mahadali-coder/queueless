"""The ground every reviewer driver stands on. No test here starts an AI tool: the only
programs started are this Python, with one line of code."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import local_models
import reviewers
import setups
from reviewers import Seat

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ("LOCAL_BASE_URL=http://marker-host.example:8000/v1\n"
         "LOCAL_CODING_MODEL=marker-coding-model\nLOCAL_FAST_MODEL=marker-fast-model\n")
DRIVER = '''import reviewers


def reviewer(setup, model, root, environ):
    return reviewers.Reviewer(key=setup.key, label="Stand-in", binary="stand-in",
                              sign_in="stand-in login", command=lambda call: ["stand-in", model],
                              read_answer=lambda call, done: done.out)
'''


def python(code):
    return [sys.executable, "-c", code]


def setup(key):
    return setups.load(ROOT)[key]


def local(more=""):
    return local_models.read(LOCAL + more)


# --- starting a program ------------------------------------------------------------------

def test_start_gives_the_exit_code_and_what_the_program_printed(tmp_path):
    done = reviewers.start(python("import os, sys; print(os.getcwd()); print(os.environ['A']); "
                                  "print('oops', file=sys.stderr); sys.exit(3)"),
                           tmp_path, {"A": "from-the-caller", "PATH": os.environ["PATH"]}, 30)
    assert done.code == 3 and done.err.strip() == "oops"
    assert done.out.split() == [str(tmp_path), "from-the-caller"]


def test_start_gives_the_program_nothing_to_read_so_it_cannot_wait_for_a_person(tmp_path):
    done = reviewers.start(python("import sys; print(repr(sys.stdin.read()))"), tmp_path,
                           os.environ, 30)
    assert (done.code, done.out.strip()) == (0, "''")


def test_a_program_that_hangs_is_ended_with_what_it_started_and_the_code_is_none(tmp_path):
    mark = tmp_path / "child.pid"
    code = ("import subprocess, sys, time; "
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            f"open({str(mark)!r}, 'w').write(str(child.pid)); print('started', flush=True); "
            "time.sleep(60)")
    began = time.monotonic()
    done = reviewers.start(python(code), tmp_path, os.environ, 1.5)
    assert time.monotonic() - began < 20
    assert done.code is None and "started" in done.out
    child = int(mark.read_text())
    for _ in range(50):                 # the child of the program is gone too
        if not Path(f"/proc/{child}").exists() or "zombie" in _state(child):
            break
        time.sleep(0.1)
    else:
        raise AssertionError("the program's own child is still running")


def _state(pid):
    try:
        return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True,
                              text=True, check=False).stdout.replace("Z", "zombie")
    except OSError:
        return "zombie"


def test_a_program_that_cannot_start_is_an_answer_and_not_a_crash(tmp_path):
    done = reviewers.start(["no-such-program-of-the-factory"], tmp_path, os.environ, 5)
    assert done.code == 127 and done.out == "" and "could not start" in done.err


def test_a_stop_with_ctrl_c_ends_the_program_before_it_goes_on(tmp_path, monkeypatch):
    seen = []

    def interrupted(self, *args, **kwargs):
        seen.append(self)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        reviewers.start(python("import time; time.sleep(60)"), tmp_path, os.environ, 30)
    assert seen[0].wait(timeout=10) != 0        # it was ended, not left behind


# --- finding the driver of a setup ---------------------------------------------------------

def factory_with(tmp_path, name="codex/cx_review.py", text=DRIVER):
    path = tmp_path / "factory" / "ai-tools" / name
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return tmp_path


def test_the_driver_of_a_setup_is_the_file_of_its_tool(tmp_path):
    assert reviewers.FILES == {"codex": "codex/cx_review.py",
                               "claude-code": "claude-code/cc_review.py",
                               "qwen-code": "qwen-code/qc_review.py"}
    found = reviewers.load(setup("codex"), "m1", tmp_path, {}, factory=factory_with(tmp_path))
    assert (found.key, found.label, found.binary) == ("codex", "Stand-in", "stand-in")
    call = reviewers.Call("spec", "strongest", "The prompt.\n", "Read it.", tmp_path, tmp_path)
    assert found.command(call) == ["stand-in", "m1"]
    assert call.prompt == "The prompt.\n\nRead it.\n"


def test_two_setups_of_one_tool_share_one_driver(tmp_path):
    factory = factory_with(tmp_path, "claude-code/cc_review.py")
    for key in ("claude-code", "claude-code-local"):
        assert reviewers.load(setup(key), "", tmp_path, {}, factory=factory).key == key


def test_a_driver_that_is_not_there_is_named_with_its_path(tmp_path):
    with pytest.raises(reviewers.NotReady) as error:
        reviewers.load(setup("codex"), "", tmp_path, {}, factory=tmp_path)
    assert "factory/ai-tools/codex/cx_review.py" in str(error.value)


def test_a_setup_that_cannot_review_is_a_wrong_setting(tmp_path):
    factory = factory_with(tmp_path)
    for key in ("opencode", "codex-local"):
        with pytest.raises(reviewers.Broken, match="has no reviewer driver"):
            reviewers.load(setup(key), "", tmp_path, {}, factory=factory)


def test_every_reviewer_of_the_list_has_a_place_for_its_driver():
    for key, listed in setups.load(ROOT).items():
        assert (listed.needs in reviewers.FILES) or not listed.reviews, key
    for name in reviewers.FILES.values():       # a driver that is there belongs to a reviewer
        if (ROOT / "factory" / "ai-tools" / name).is_file():
            tool = next(tool for tool, file in reviewers.FILES.items() if file == name)
            assert any(s.reviews and s.needs == tool for s in setups.load(ROOT).values())


def test_the_defaults_of_a_driver_change_nothing_and_run_as_the_person(tmp_path):
    made = reviewers.Reviewer(key="k", label="L", binary="b", sign_in="b login",
                              command=lambda call: ["b"], read_answer=lambda call, done: done.out)
    call = reviewers.Call("spec", "strongest", "p", "r", tmp_path, tmp_path / "answer.txt")
    made.set_up(call)
    assert list(tmp_path.iterdir()) == []
    env = made.environment({"HOME": "/home/someone", "PWD": "/the/real/repository"}, call)
    assert env == {"HOME": "/home/someone"}     # PWD is not passed on
    assert made.ready(lambda *args: reviewers.Done(1, "", ""), {}) is None


# --- the model setting ----------------------------------------------------------------------

def test_a_hosted_reviewer_takes_any_model_name_and_a_local_one_only_a_role():
    assert reviewers.model_setting(setup("codex"), "") == ""
    assert reviewers.model_setting(setup("codex"), " some-model ") == "some-model"
    assert reviewers.model_setting(setup("qwen-code"), "") == "coding"
    assert reviewers.model_setting(setup("qwen-code"), "fast") == "fast"
    with pytest.raises(reviewers.Broken) as error:
        reviewers.model_setting(setup("qwen-code"), "marker-coding-model")
    assert "coding" in str(error.value) and "fast" in str(error.value)
    assert "marker-coding-model" not in str(error.value)      # a model's name is never repeated


# --- who sat in which seat, and what kind of second opinion it was ---------------------------

def test_a_seat_says_the_tool_and_the_kind_of_model_and_never_a_local_models_name():
    first = reviewers.seat(setup("claude-code"), "", None)
    assert first == Seat("claude-code", "Claude Code", False, "anthropic", "")
    assert reviewers.describe(first) == "Claude Code, frontier model (`claude-code`)"
    codex = reviewers.seat(setup("codex"), "some-model", None)
    assert reviewers.describe(codex) == "Codex, frontier model, some-model (`codex`)"
    qwen = reviewers.seat(setup("qwen-code"), "fast", local("LOCAL_FAST_FAMILY=family-b\n"))
    assert qwen == Seat("qwen-code", "Qwen Code", True, "family-b", "fast")
    assert reviewers.describe(qwen) == "Qwen Code, local fast model (`qwen-code`)"
    assert "marker" not in reviewers.describe(qwen) and "family-b" not in reviewers.describe(qwen)


def test_a_local_seat_without_the_local_file_is_still_a_local_seat():
    assert reviewers.seat(setup("qwen-code"), "", None) == Seat(
        "qwen-code", "Qwen Code", True, "local", "coding")


def test_when_one_model_does_both_roles_the_fast_seat_is_the_coding_seat():
    both = local_models.read(LOCAL.replace("marker-fast-model", "marker-coding-model")
                             + "LOCAL_FAST_FAMILY=family-b\n")
    assert reviewers.seat(setup("qwen-code"), "fast", both).model == "coding"
    assert reviewers.seat(setup("qwen-code"), "fast", both).family == "local"


@pytest.mark.parametrize("first, second, model, more, line", [
    ("claude-code", "codex", "", "", reviewers.DIFFERENT),
    ("claude-code", "claude-code", "another-model", "", reviewers.OTHER_MODEL),
    ("claude-code", "claude-code", "", "", reviewers.SAME_MODEL),
    ("qwen-code", "codex", "", "", reviewers.DIFFERENT),               # local builds
    ("qwen-code", "claude-code", "", "", reviewers.DIFFERENT),
    ("claude-code", "qwen-code", "", "", reviewers.DIFFERENT),
    ("qwen-code", "qwen-code", "", "", reviewers.SAME_MODEL),
    ("qwen-code", "claude-code-local", "", "", reviewers.SAME_MODEL),  # both: the coding model
    ("qwen-code", "qwen-code", "fast", "", reviewers.OTHER_MODEL),
    ("qwen-code", "qwen-code", "fast", "LOCAL_FAMILY=family-a\n", reviewers.OTHER_MODEL),
    ("qwen-code", "qwen-code", "fast", "LOCAL_FAST_FAMILY=family-b\n", reviewers.DIFFERENT),
    ("qwen-code", "qwen-code", "fast", "LOCAL_FAMILY=family-a\nLOCAL_FAST_FAMILY=family-b\n",
     reviewers.DIFFERENT),
    ("qwen-code", "qwen-code", "fast", "LOCAL_FAMILY=family-a\nLOCAL_FAST_FAMILY=family-a\n",
     reviewers.OTHER_MODEL),
])
def test_the_report_line_says_what_kind_of_second_opinion_it_was(first, second, model, more, line):
    values = local(more)
    one = reviewers.seat(setup(first), "", values)
    two = reviewers.seat(setup(second), reviewers.model_setting(setup(second), model), values)
    assert reviewers.relation(one, two) == line


def test_the_three_lines_are_the_ones_of_the_spec():
    assert reviewers.DIFFERENT == "Cross-check by a different model family."
    assert reviewers.OTHER_MODEL == ("Second look by the same family, on another model. Models "
                                     "of one family tend to miss the same things.")
    assert reviewers.SAME_MODEL == "Second look by the same model in a fresh session."


def test_a_seat_goes_to_a_file_and_comes_back_the_same():
    seat = reviewers.seat(setup("qwen-code"), "fast", local("LOCAL_FAST_FAMILY=family-b\n"))
    assert reviewers.seat_from(reviewers.seat_data(seat)) == seat
    for broken in (None, [], {"setup": "x"}, {**reviewers.seat_data(seat), "local": "yes"}):
        assert reviewers.seat_from(broken) is None


def test_the_first_seat_is_the_setup_that_validate_wrote_down(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(LOCAL + "LOCAL_FAMILY=family-a\n")
    first = reviewers.first_seat({"first_setup": "qwen-code"}, tmp_path, ROOT)
    assert first == Seat("qwen-code", "Qwen Code", True, "family-a", "coding")
    assert reviewers.first_seat({"first_setup": "claude-code"}, tmp_path, ROOT).setup == (
        "claude-code")
    for older in ({}, {"first_setup": "a-setup-that-is-gone"}, {"first_setup": 7}, None):
        assert reviewers.first_seat(older, tmp_path, ROOT).setup == "claude-code"
    assert reviewers.first_seat({"first_setup": "codex"}, tmp_path, tmp_path) is None
    assert reviewers.local_values(tmp_path / "nowhere") is None


# --- family: by-model (opencode-frontier): the provider of OPENCODE_MODEL --------------------

@pytest.mark.parametrize("value, family", [("anthropic/some-model", "anthropic"),
                                           ("openai/some-model", "openai"),
                                           ("google/some-model", "google"),
                                           ("some-provider/a/b", "some-provider")])
def test_by_model_family_is_the_provider(value, family):
    frontier = setup("opencode-frontier")
    assert frontier.family == "by-model" and not frontier.local
    config = {"OPENCODE_MODEL": value}
    assert reviewers.family_of(frontier, config, None) == family
    assert reviewers.family_of(frontier, config, local()) == family
    seat = reviewers.seat(frontier, "", None, config)
    # Review M2: the seat names the model it builds with, so a reviewer of the same family
    # with no model named is "another model", never "the same model".
    assert seat == Seat("opencode-frontier", "OpenCode", False, family, value)
    assert reviewers.describe(seat) == f"OpenCode, frontier model, {value} (`opencode-frontier`)"
    # Other setups: as the seat always gave.
    assert reviewers.family_of(setup("codex"), config, None) == "openai"
    assert reviewers.family_of(setup("qwen-code"), config, None) == "local"
    assert reviewers.family_of(setup("qwen-code"), config,
                               local("LOCAL_FAMILY=family-a\n")) == "family-a"


@pytest.mark.parametrize("config", [{}, {"OPENCODE_MODEL": ""}, {"OPENCODE_MODEL": "  "},
                                    {"OPENCODE_MODEL": "some-model"},
                                    {"OPENCODE_MODEL": "Anthropic/x"}])
def test_by_model_with_empty_opencode_model_is_broken_never_by_model(config):
    frontier = setup("opencode-frontier")
    message = "OPENCODE_MODEL is empty: the family of opencode-frontier is not known"
    with pytest.raises(reviewers.Broken) as error:
        reviewers.family_of(frontier, config, None)
    assert str(error.value) == message
    with pytest.raises(reviewers.Broken):
        reviewers.seat(frontier, "", None, config)
    with pytest.raises(reviewers.Broken):
        reviewers.seat(frontier, "", None)                 # no config at all


def test_the_first_seat_of_opencode_frontier_reads_the_projects_config(tmp_path):
    info = {"first_setup": "opencode-frontier"}
    assert reviewers.first_seat(info, tmp_path, ROOT) is None          # never `by-model`
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("OPENCODE_MODEL=openai/some-model\n")
    first = reviewers.first_seat(info, tmp_path, ROOT)
    assert first == Seat("opencode-frontier", "OpenCode", False, "openai", "openai/some-model")
    assert reviewers.relation(first, reviewers.seat(setup("codex"), "", None)) == (
        reviewers.OTHER_MODEL)
    assert reviewers.relation(first, reviewers.seat(setup("codex"), "openai/some-model",
                                                    None)) == reviewers.SAME_MODEL
