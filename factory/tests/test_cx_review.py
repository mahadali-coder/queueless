"""The Codex reviewer driver. No test starts Codex: the start function is a stand-in."""
import json
from pathlib import Path

import cx_review
import pytest

import cross_check
import reviewers
import setups
from review_helpers import CHECKERS, answer, branch, finding, on_path, passing, settings

ROOT = Path(__file__).resolve().parents[2]
WRITING = ("workspace-write", "danger-full-access", "--dangerously-bypass-approvals-and-sandbox",
           "--dangerously-bypass-hook-trust", "--add-dir", "--approve-for-me", "--worktree",
           "--oss")


def call(tmp_path, checker="spec"):
    work = tmp_path / "throwaway" / "work"
    work.mkdir(parents=True, exist_ok=True)
    return reviewers.Call(checker, "strongest", "You are the spec checker.\n",
                          "Read `spec.md` and `change.diff`.", work,
                          tmp_path / "throwaway" / "answer.txt")


def driver(model=""):
    # an empty local file: this machine's CODEX_MODEL and CODEX_EFFORT (#455) never count here
    return cx_review.reviewer(setups.load(ROOT)["codex"], model, ROOT,
                              {"FACTORY_LOCAL_ENV": "/dev/null"})


def test_the_command_holds_the_read_only_sandbox_of_codex(tmp_path):
    for model in ("", "some-model"):
        argv = driver(model).command(call(tmp_path))
        place = argv.index("--sandbox")
        assert argv[place + 1] == "read-only" and argv.count("--sandbox") == 1
        assert not [word for word in argv[:-1] if word in WRITING]
        assert cx_review.READ_ONLY == ("--sandbox", "read-only")


def test_codex_starts_without_a_person_in_the_folder_it_is_given(tmp_path):
    asked = call(tmp_path)
    argv = driver().command(asked)
    assert argv[:2] == ["codex", "exec"]
    assert argv[argv.index("-C") + 1] == str(asked.work)
    assert "--skip-git-repo-check" in argv          # the copy has no .git folder
    assert "--ephemeral" in argv                    # no session file is kept
    assert argv[argv.index("-o") + 1] == str(asked.answer_file)
    assert asked.work not in asked.answer_file.parents      # the answer is not among the material
    assert argv[-1] == asked.prompt and not argv[-1].startswith("-")
    assert argv[-1] == "You are the spec checker.\n\nRead `spec.md` and `change.diff`.\n"


def test_the_users_codex_config_is_ignored(tmp_path):
    # Issue #435: only the model the setup names is kept; ~/.codex/config.toml is not read.
    # Issue #455: so the reasoning level is passed, and it is the only -c.
    for model in ("", "some-model"):
        argv = driver(model).command(call(tmp_path))
        assert "--ignore-user-config" in argv[:-1]
        assert "-p" not in argv[:-1] and "--profile" not in argv[:-1]
        assert [argv[at + 1] for at, word in enumerate(argv[:-1]) if word == "-c"] == \
            ["model_reasoning_effort=high"]


def local_driver(tmp_path, text, model=""):
    """The driver with a .factory/local.env of its own (FACTORY_LOCAL_ENV names it)."""
    local = tmp_path / "local.env"
    local.write_text(text, encoding="utf-8")
    return cx_review.reviewer(setups.load(ROOT)["codex"], model, ROOT,
                              {"FACTORY_LOCAL_ENV": str(local)})


def test_the_checker_takes_codex_model_and_codex_effort(tmp_path):
    # Issue #455: the same model and level as make next, passed with --ignore-user-config
    argv = local_driver(tmp_path, "CODEX_MODEL=gpt-6.1-sol\nCODEX_EFFORT=xhigh\n"
                        ).command(call(tmp_path))
    assert "--ignore-user-config" in argv
    assert argv[argv.index("-m") + 1] == "gpt-6.1-sol"
    assert argv[argv.index("-c") + 1] == "model_reasoning_effort=xhigh"
    assert argv[-1] == call(tmp_path).prompt


def test_the_setups_model_wins_over_codex_model(tmp_path):
    argv = local_driver(tmp_path, "CODEX_MODEL=gpt-6.1-sol\n", "gpt-9").command(call(tmp_path))
    assert argv[argv.index("-m") + 1] == "gpt-9" and argv.count("-m") == 1


@pytest.mark.parametrize("text", ["CODEX_MODEL=-x\nCODEX_EFFORT=max\n", "CODEX_MODEL=\n"])
def test_a_bad_or_empty_value_gives_codex_its_default_at_high(tmp_path, text):
    argv = local_driver(tmp_path, text).command(call(tmp_path))
    assert "-m" not in argv and "-x" not in argv
    assert argv[argv.index("-c") + 1] == "model_reasoning_effort=high"


def sandbox(write_through=False, code=1, start_code=0):
    """A stand-in for `codex sandbox`. `write_through`: it lets the write happen."""
    seen = []

    def start(argv, cwd, env, limit):
        seen.append(list(argv))
        assert argv[:4] == ["codex", "sandbox", "-P", ":read-only"], argv
        assert argv[argv.index("-C") + 1] == str(cwd)
        command = argv[argv.index("--") + 1:]
        if command == ["true"]:
            return reviewers.Done(start_code, "", "")
        assert command[0] == "touch" and Path(command[1]).parent == Path(cwd)
        if write_through:
            Path(command[1]).write_text("")
        return reviewers.Done(0 if write_through else code, "", "Read-only file system")

    return start, seen


def test_the_read_only_check_passes_when_the_sandbox_refuses_the_write():
    start, seen = sandbox()
    assert driver().isolated(start, {}) is None
    assert len(seen) == 2


@pytest.mark.parametrize("start_code, words", [(1, "did not start"), (None, "did not start"),
                                               (127, "did not start")])
def test_the_read_only_check_fails_when_the_sandbox_cannot_start(start_code, words):
    start, seen = sandbox(start_code=start_code)
    reason = driver().isolated(start, {})
    assert reason and words in reason and len(seen) == 1


def test_the_read_only_check_fails_when_the_write_goes_through():
    start, _ = sandbox(write_through=True)
    reason = driver().isolated(start, {})
    assert reason and "let a write through" in reason


def test_the_read_only_check_counts_a_touch_that_times_out_as_a_write_through():
    start, _ = sandbox(code=None)
    reason = driver().isolated(start, {})
    assert reason and "let a write through" in reason


def test_the_read_only_check_fails_when_the_write_ends_well_without_a_file():
    start, _ = sandbox(code=0)
    reason = driver().isolated(start, {})
    assert reason and "let a write through" in reason


def test_a_model_is_named_only_when_the_project_names_one(tmp_path):
    assert "-m" not in driver().command(call(tmp_path))
    argv = driver("some-model").command(call(tmp_path))
    assert argv[argv.index("-m") + 1] == "some-model" and argv[-1].startswith("You are")


def test_the_answer_is_the_last_message_codex_wrote_and_nothing_else(tmp_path):
    asked = call(tmp_path)
    done = reviewers.Done(0, "thinking out loud\n", "")
    assert driver().read_answer(asked, done) == ""          # no file: no answer
    asked.answer_file.write_text('{"validator": "spec"}\n')
    assert driver().read_answer(asked, done) == '{"validator": "spec"}\n'


def test_codex_itself_is_asked_whether_it_is_signed_in():
    seen = []

    def start(argv, cwd, env, limit):
        seen.append((argv, dict(env)))
        return reviewers.Done(0, "Logged in\n", "")

    assert driver().ready(start, {"HOME": "/home/someone"}) is None
    assert seen == [(["codex", "login", "status"], {"HOME": "/home/someone"})]


@pytest.mark.parametrize("done", [reviewers.Done(1, "Not logged in\n", ""),
                                  reviewers.Done(None, "", ""),
                                  reviewers.Done(127, "", "codex could not start")])
def test_codex_that_is_not_signed_in_or_does_not_say_is_not_ready(done):
    reason = driver().ready(lambda *args: done, {})
    assert reason == "Codex is not signed in, or did not say so in time."
    assert driver().sign_in == "codex login"


def test_codex_runs_as_the_person_and_the_factory_hands_it_no_key(tmp_path):
    made = driver()
    environ = {"HOME": "/home/someone", "PATH": "/usr/bin", "PWD": "/the/real/repository"}
    assert made.environment(environ, call(tmp_path)) == {"HOME": "/home/someone",
                                                         "PATH": "/usr/bin"}
    words = " ".join(made.command(call(tmp_path))[:-1]).lower()
    assert not [word for word in ("key", "token", "secret", "password") if word in words]


def test_only_the_setup_codex_is_served():
    with pytest.raises(reviewers.Broken, match="codex-local"):
        cx_review.reviewer(setups.load(ROOT)["codex-local"], "", ROOT, {})


def test_the_core_finds_the_driver_and_a_whole_review_runs_through_it(repo, tmp_path, capsys):
    branch(repo)
    seen = []

    def start(argv, cwd, env, limit):
        if argv[:3] == ["codex", "login", "status"]:
            return reviewers.Done(0, "", "")
        seen.append(argv)
        checker = next(name for name in CHECKERS if f"You are the {name} checker" in argv[-1])
        verdict = "FAIL" if checker == "security" else "PASS"
        found = [finding()] if checker == "security" else []
        Path(argv[argv.index("-o") + 1]).write_text(answer(checker, verdict, found))
        return reviewers.Done(0, "", "")

    code = cross_check.main(["--root", str(repo), "--task", "t1"],
                            config_file=settings(tmp_path), gate=passing, start=start,
                            which=on_path, environ={})
    out = capsys.readouterr().out
    assert code == 0 and len(seen) == 5
    assert all(argv[argv.index("--sandbox") + 1] == "read-only" for argv in seen)
    assert "the second reviewer is `codex` (Codex)" in out
    text = (repo / ".factory" / "reports" / "t1-validate.md").read_text()
    assert "Codex, frontier model (`codex`)" in text and "a key in the code" in text


def test_codex_starts_in_the_copy_and_an_answer_of_one_question_is_never_read_as_the_next(
        repo, tmp_path, capsys):
    branch(repo)
    seen = []

    def start(argv, cwd, env, limit):
        if argv[:3] == ["codex", "login", "status"]:
            return reviewers.Done(0, "", "")
        folder = Path(argv[argv.index("-C") + 1])
        assert folder == Path(cwd) and (folder / "a.txt").read_text() == 'API_KEY = "abc"\n'
        assert not (folder / ".git").exists() and repo not in (folder, *folder.parents)
        assert "`second-review-material/change.diff`" in argv[-1]
        assert (folder / "second-review-material" / "change.diff").is_file()
        seen.append(folder)
        checker = next(name for name in CHECKERS if f"You are the {name} checker" in argv[-1])
        if checker == "spec":                       # only the first question is answered
            Path(argv[argv.index("-o") + 1]).write_text(answer(checker))
        return reviewers.Done(0, "", "")

    code = cross_check.main(["--root", str(repo), "--task", "t1"],
                            config_file=settings(tmp_path), gate=passing, start=start,
                            which=on_path, environ={})
    capsys.readouterr()
    assert code == 0 and len(seen) == 9 and len(set(seen)) == 1
    saved = json.loads((repo / ".factory" / "reports" / "t1-validate" / "second"
                        / "security.json").read_text())
    assert saved["valid"] is False and saved["problem"].endswith("the tool gave no answer")
