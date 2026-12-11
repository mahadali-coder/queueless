"""`make start ISSUE=<n> NAME=<short-name>` (issue #29, step P2-S56): the branch `<n>-<name>` from
origin's main, one empty commit "Start #<n>", and the person's own push (the pre-push gate runs).
Each test has a clone of its own and a bare repository as `origin`."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import board
import progress_check
import start_work
from make_helpers import copy_makefiles

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "factory" / "scripts" / "start_work.py"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def identity(repo):
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.org")
    git(repo, "config", "commit.gpgsign", "false")


@pytest.fixture
def clone(tmp_path):
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    seed = tmp_path / "seed"
    git(tmp_path, "clone", "-q", str(origin), str(seed))
    identity(seed)
    (seed / "README.md").write_text("a seed file\n")
    (seed / "progress").mkdir()
    (seed / "progress" / "step-index.txt").write_text("P1-S1\n")
    # The starter's own case: STEP= is required (issue #333). `project` below turns it off.
    (seed / ".factory").mkdir()
    (seed / ".factory" / "config.env").write_text("STEP_RECORD=on\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "first", "-m", "Step: P1-S1")
    git(seed, "push", "-q", "origin", "main")
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    identity(work)
    return work


@pytest.fixture
def project(clone):
    """A project: STEP_RECORD=off on origin's main (issue #333)."""
    (clone / ".factory" / "config.env").write_text("# settings\nSTEP_RECORD=off\n")
    git(clone, "commit", "-q", "-am", "A project", "-m", "Step: P1-S1")
    git(clone, "push", "-q", "origin", "main")
    return clone


def origin_of(clone):
    return Path(git(clone, "remote", "get-url", "origin"))


def run(clone, issue="29", name="board-start", step="P7-S9", co_author=None):
    # `--name=<value>`, as the Makefile writes it: a value that starts with a dash stays a value
    words = [f"--issue={issue}", f"--name={name}", f"--step={step}", "--repo", str(clone)]
    if co_author is not None:
        words.append(f"--co-author={co_author}")
    return start_work.main(words)


def test_it_makes_the_branch_commits_once_and_pushes(clone, capsys):
    assert run(clone) == 0
    out = capsys.readouterr().out
    assert "29-board-start" in out
    assert git(clone, "branch", "--show-current") == "29-board-start"
    remote = git(origin_of(clone), "rev-parse", "refs/heads/29-board-start")
    assert remote == git(clone, "rev-parse", "HEAD")
    assert git(clone, "log", "-1", "--format=%B") == "Start #29\n\nStep: P7-S9"
    # an empty commit right on top of origin's main
    assert git(clone, "rev-parse", "HEAD^") == git(clone, "rev-parse", "origin/main")
    assert git(clone, "rev-parse", "HEAD^{tree}") == git(clone, "rev-parse", "HEAD^^{tree}")
    assert git(clone, "rev-list", "--count", "origin/main..HEAD") == "1"
    # the branch follows its own copy on origin, so a later `git push` needs nothing more
    assert git(clone, "rev-parse", "--abbrev-ref", "@{upstream}") == "origin/29-board-start"


def test_it_ends_with_the_next_step(clone, capsys):
    # Issue #414: the last line says where the work goes on: this folder, the new branch, the
    # person's AI tool.
    assert run(clone) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last == (f"next: open your AI tool in {clone.resolve()} (branch 29-board-start) "
                    "and write the first test.")


def test_the_usage_shows_the_whole_syntax_and_step_only_where_the_record_is_on():
    # Issue #414
    assert start_work.USAGE.startswith("make start ISSUE=<n> NAME=<short-name> ")
    assert "[STEP=<step>, only where STEP_RECORD=on]" in start_work.USAGE
    assert "[BASE=<branch>]" in start_work.USAGE and "[CO_AUTHOR=<who>]" in start_work.USAGE


# STEP_RECORD (issue #333): on a project the issue number is the link, not a step.

def test_on_a_project_no_step_is_needed_and_the_start_commit_has_no_step_line(project, capsys):
    assert run(project, step="") == 0
    assert git(project, "branch", "--show-current") == "29-board-start"
    assert git(project, "log", "-1", "--format=%B") == "Start #29"
    assert git(origin_of(project), "rev-parse", "refs/heads/29-board-start") == git(
        project, "rev-parse", "HEAD")
    assert progress_check.main(["--repo", str(project), "--range", "origin/main..HEAD",
                                "--step-record", "on"]) == 0


def test_on_a_project_a_co_author_follows_the_title(project):
    assert run(project, step="", co_author="A Helper <helper@example.org>") == 0
    assert git(project, "log", "-1", "--format=%B") == (
        "Start #29\n\nCo-Authored-By: A Helper <helper@example.org>")


def test_on_a_project_a_step_that_is_given_is_still_written(project):
    assert run(project, step="P3-S2") == 0
    assert git(project, "log", "-1", "--format=%B") == "Start #29\n\nStep: P3-S2"


def test_on_a_project_a_bad_step_that_is_given_is_refused(project, capsys):
    assert run(project, step="p3") == 2
    assert "STEP=" in capsys.readouterr().err
    assert git(project, "branch", "--show-current") == "main"


def test_the_function_can_be_called_with_no_step(project):
    # `make next` (next_task.py) calls it so on a project, where an issue has no step.
    assert start_work.start(project, "29", "board-start") == "29-board-start"
    assert git(project, "log", "-1", "--format=%B") == "Start #29"


def test_in_the_starter_the_function_with_no_step_is_refused(clone):
    with pytest.raises(start_work.Refused, match="STEP="):
        start_work.start(clone, "29", "board-start")


def test_the_branch_name_is_one_the_board_reads_and_the_commit_passes_the_progress_check(clone):
    assert run(clone, "7", "add-login-2") == 0
    match = board.BRANCH_RULE.match(git(clone, "branch", "--show-current"))
    assert match and match.group(1) == "7"
    assert progress_check.main(["--repo", str(clone), "--range", "origin/main..HEAD"]) == 0


def test_the_start_commit_carries_the_step_line_and_no_trailer_unless_one_is_given(clone):
    assert run(clone, step="P2-S71") == 0
    message = git(clone, "log", "-1", "--format=%B")
    assert message == "Start #29\n\nStep: P2-S71"
    assert "Co-Authored-By" not in message


def test_a_co_author_is_added_as_a_trailer_after_the_step_line(clone):
    assert run(clone, co_author="A Helper <helper@example.org>") == 0
    assert git(clone, "log", "-1", "--format=%B") == (
        "Start #29\n\nStep: P7-S9\n\nCo-Authored-By: A Helper <helper@example.org>")


def test_the_start_commit_with_a_new_step_passes_the_progress_check(clone):
    # the step has no entry yet: the entry comes with the first task commit
    assert run(clone, step="P9-S99", co_author="A Helper <helper@example.org>") == 0
    assert progress_check.main(["--repo", str(clone), "--range", "origin/main..HEAD"]) == 0


@pytest.mark.parametrize("step", ["", "P7", "S9", "p7-s9", "P7-S9 x", "P7-S9\nx", " P7-S9",
                                  "P7-S", "--x"])
def test_no_step_or_a_bad_step_stops_with_one_line_naming_step(clone, step, capsys):
    assert run(clone, step=step) == 2
    err = capsys.readouterr().err
    assert "STEP=" in err and len(err.strip().splitlines()) == 1
    assert git(clone, "branch", "--show-current") == "main"
    assert git(origin_of(clone), "branch", "--list") == "* main"


@pytest.mark.parametrize("who", ["", "no angle brackets", "A <b@c.d>\nStep: P1-S1"])
def test_a_bad_co_author_is_refused_before_any_branch(clone, who, capsys):
    assert run(clone, co_author=who) == 2
    assert "CO_AUTHOR" in capsys.readouterr().err
    assert git(clone, "branch", "--show-current") == "main"


def test_it_starts_from_origins_main_now_not_the_local_main(clone, tmp_path):
    # origin's main moves on after the clone; the local main has a commit of its own
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(origin_of(clone)), str(other))
    identity(other)
    (other / "new.txt").write_text("new\n")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "newer", "-m", "Step: P1-S1")
    git(other, "push", "-q", "origin", "main")
    (clone / "local.txt").write_text("mine\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "local only", "-m", "Step: P1-S1")
    assert run(clone) == 0
    assert git(clone, "rev-parse", "HEAD^") == git(other, "rev-parse", "HEAD")
    assert not (clone / "local.txt").exists()


@pytest.mark.parametrize("issue", ["0", "-1", "abc", "1.5", "", " 3", "3 ", "+3", "03", "١٢"])
def test_an_issue_that_is_not_a_positive_whole_number_is_refused(clone, issue, capsys):
    assert run(clone, issue=issue) == 2
    assert "ISSUE" in capsys.readouterr().err
    assert git(clone, "branch", "--show-current") == "main"
    assert git(origin_of(clone), "branch", "--list") == "* main"


@pytest.mark.parametrize("name", ["", "Add", "a_b", "a b", "-x", "a/b", "ä", "x;rm", "a.b",
                                  "x" * 61])
def test_a_name_not_of_lowercase_letters_digits_and_dashes_is_refused(clone, name, capsys):
    assert run(clone, name=name) == 2
    assert "NAME" in capsys.readouterr().err
    assert git(clone, "branch", "--show-current") == "main"


@pytest.mark.parametrize("change", ["modified", "staged", "untracked"])
def test_a_working_tree_with_changes_is_refused(clone, change, capsys):
    if change == "untracked":
        (clone / "new.txt").write_text("x\n")
    else:
        (clone / "README.md").write_text("changed\n")
        if change == "staged":
            git(clone, "add", "README.md")
    assert run(clone) == 2
    assert "changes" in capsys.readouterr().err
    assert git(clone, "branch", "--show-current") == "main"
    assert git(origin_of(clone), "branch", "--list") == "* main"


def test_a_branch_that_exists_here_is_refused(clone, capsys):
    git(clone, "branch", "29-board-start")
    before = git(clone, "rev-parse", "29-board-start")
    assert run(clone) == 2
    assert "already exists" in capsys.readouterr().err
    assert git(clone, "rev-parse", "29-board-start") == before
    assert git(clone, "branch", "--show-current") == "main"


def test_a_branch_that_exists_on_origin_is_refused(clone, tmp_path, capsys):
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(origin_of(clone)), str(other))
    git(other, "push", "-q", "origin", "main:29-board-start")
    assert run(clone) == 2
    assert "already exists" in capsys.readouterr().err
    assert git(clone, "branch", "--show-current") == "main"


def test_the_push_runs_the_pre_push_hook_and_a_refusal_is_said(clone, capsys):
    seen = clone.parent / "hook-ran"
    hook = clone / ".git" / "hooks" / "pre-push"
    hook.write_text(f'#!/bin/sh\ntouch "{seen}"\nexit 1\n')
    hook.chmod(0o755)
    assert run(clone) == 2
    err = capsys.readouterr().err
    assert seen.exists()                                    # the gate was not skipped
    assert "git push -u origin 29-board-start" in err       # how to try again
    assert git(origin_of(clone), "branch", "--list") == "* main"
    assert git(clone, "branch", "--show-current") == "29-board-start"


def test_a_failed_fetch_stops_before_any_branch(clone, capsys):
    git(clone, "remote", "set-url", "origin", str(clone.parent / "nowhere.git"))
    assert run(clone) == 2
    assert capsys.readouterr().err
    assert git(clone, "branch", "--list") == "* main"


def test_the_script_uses_the_standard_library_and_no_token():
    # progress_check (its reader of STEP_RECORD, issue #333) holds the same rule.
    for script in (SCRIPT, SCRIPT.parent / "progress_check.py"):
        text = script.read_text(encoding="utf-8")
        for word in ("TOKEN", "token", "gh ", '"gh"', "--no-verify", "--force", "-f\""):
            assert word not in text, (script.name, word)
        imports = [line.split()[1].split(".")[0] for line in text.splitlines()
                   if line.startswith(("import ", "from ")) and "__future__" not in line]
        for name in imports:
            assert name in ("argparse", "os", "re", "subprocess", "sys", "pathlib",
                            "progress_check"), (script.name, name)


# `make start`: the values reach the script through the environment, never as shell code.

pytestmark_make = pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")
SHOW = "import json, os, sys; print(json.dumps([sys.argv[1:], os.environ.get('ISSUE'), " \
       "os.environ.get('NAME')]))"


OUTER_MAKE = ("MAKEFLAGS", "MAKELEVEL", "MFLAGS")


def make(tmp_path, *words, env=None, script=SHOW):
    """`make start` in a copy. What an outer make hands down (issue #101: the values of
    `make start ISSUE=<n> NAME=<name>` ride in MAKEFLAGS) is dropped, as in test_factory_mk."""
    import os
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text(script)
    given = os.environ if env is None else env
    clean = {key: value for key, value in given.items() if key not in OUTER_MAKE}
    return subprocess.run(["make", "-s", "start", f"FACTORY_RUN=python3 {tmp_path / 'show.py'}",
                           *words], cwd=tmp_path, capture_output=True, text=True, check=False,
                          env=clean)


@pytestmark_make
@pytest.mark.parametrize("name", ["board-start", "a;touch pwned", "$$(touch pwned)", "-x"])
def test_make_start_hands_the_values_to_the_script_as_they_are(tmp_path, name):
    done = make(tmp_path, "ISSUE=29", f"NAME={name}", "STEP=P7-S9")
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "pwned").exists()
    words, issue, given = json.loads(done.stdout.splitlines()[0])
    expected = name.replace("$$", "$")
    assert words[-4:] == ["--issue=29", f"--name={expected}", "--step=P7-S9", "--base=main"]
    assert issue == "29" and given == expected


@pytestmark_make
def test_make_start_wants_both_values_on_the_command_line(tmp_path):
    import os
    env = {**os.environ, "NAME": "from-the-shell", "ISSUE": "5"}
    done = make(tmp_path, env=env)
    assert done.returncode == 2
    # Issue #414: the whole usage, the one the script names too.
    assert start_work.USAGE in done.stderr
    done = make(tmp_path, "ISSUE=5", env=env)
    assert done.returncode == 2
    # STEP counts only from the command line too; without it the script decides (issue #333).
    done = make(tmp_path, "ISSUE=5", "NAME=x", env={**env, "STEP": "P7-S9"})
    assert done.returncode == 0, done.stderr
    words = json.loads(done.stdout.splitlines()[0])[0]
    assert words[-4:] == ["--issue=5", "--name=x", "--step=", "--base=main"]


@pytestmark_make
def test_make_start_reads_co_author_only_from_the_command_line(tmp_path):
    import os
    done = make(tmp_path, "ISSUE=5", "NAME=x", "STEP=P7-S9",
                env={**os.environ, "CO_AUTHOR": "A B <a@b.c>"})
    assert done.returncode == 0, done.stderr
    assert not any(w.startswith("--co-author") for w in json.loads(done.stdout.splitlines()[0])[0])


@pytestmark_make
def test_make_start_hands_step_and_co_author_to_the_script(tmp_path):
    done = make(tmp_path, "ISSUE=5", "NAME=x", "STEP=P7-S9", "CO_AUTHOR=A B <a@b.c>")
    assert done.returncode == 0, done.stderr
    words = json.loads(done.stdout.splitlines()[0])[0]
    assert "--step=P7-S9" in words and "--co-author=A B <a@b.c>" in words
    done = make(tmp_path, "ISSUE=5", "NAME=x", "STEP=P7-S9")
    assert not any(w.startswith("--co-author") for w in json.loads(done.stdout.splitlines()[0])[0])



@pytestmark_make
def test_the_values_of_an_outer_make_start_do_not_reach_the_inner_make(tmp_path, monkeypatch):
    # Issue #101: `make start ISSUE=<n> NAME=<name>` hands its command-line values to every
    # child in MAKEFLAGS, so the pre-push gate's tests ran with them.
    monkeypatch.setenv("MAKEFLAGS", "s -- NAME=outer ISSUE=7")
    monkeypatch.setenv("MAKELEVEL", "1")
    monkeypatch.setenv("MFLAGS", "-s")
    assert make(tmp_path).returncode == 2
    assert make(tmp_path, "ISSUE=5").returncode == 2
    done = make(tmp_path, "ISSUE=29", "NAME=inner", "STEP=P7-S9")
    assert done.returncode == 0, done.stderr
    _, issue, given = json.loads(done.stdout.splitlines()[0])
    assert (issue, given) == ("29", "inner")

# Issue #40: work built in a long-lived "way" branch starts from that branch, not from main.

def way_branch(clone, tmp_path, name="way/frontier"):
    """A branch on origin, one commit ahead of main. Returns that commit."""
    other = tmp_path / "way-maker"
    git(tmp_path, "clone", "-q", str(origin_of(clone)), str(other))
    identity(other)
    git(other, "switch", "-q", "-c", name)
    (other / "way.txt").write_text("the way's work\n")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "way work", "-m", "Step: P1-S1")
    git(other, "push", "-q", "origin", name)
    return git(other, "rev-parse", "HEAD")


def run_from(clone, base, issue="40", name="f3"):
    return start_work.main([f"--issue={issue}", f"--name={name}", f"--base={base}",
                            "--step=P7-S9", "--repo", str(clone)])


def test_with_a_base_it_starts_from_that_branch_on_origin(clone, tmp_path, capsys):
    tip = way_branch(clone, tmp_path)
    assert run_from(clone, "way/frontier") == 0
    assert git(clone, "rev-parse", "HEAD^") == tip
    assert (clone / "way.txt").exists()
    assert git(clone, "log", "-1", "--format=%B") == "Start #40\n\nStep: P7-S9"
    assert git(origin_of(clone), "rev-parse", "refs/heads/40-f3") == git(clone, "rev-parse",
                                                                          "HEAD")
    out = capsys.readouterr().out
    assert "from way/frontier" in out and "into way/frontier" in out


def test_with_no_base_it_still_starts_from_main(clone, tmp_path):
    way_branch(clone, tmp_path)
    assert run(clone) == 0
    assert git(clone, "rev-parse", "HEAD^") == git(clone, "rev-parse", "origin/main")


def test_the_push_from_a_base_checks_the_changes_since_that_base(clone, tmp_path,
                                                                 monkeypatch):
    # The pre-push gate compares with CHECK_BASE, as CI compares with the pull request's base.
    monkeypatch.delenv("CHECK_BASE", raising=False)
    way_branch(clone, tmp_path)
    seen = clone.parent / "check-base"
    hook = clone / ".git" / "hooks" / "pre-push"
    hook.write_text(f'#!/bin/sh\nprintf "%s" "${{CHECK_BASE-unset}}" > "{seen}"\n')
    hook.chmod(0o755)
    assert run_from(clone, "way/frontier") == 0
    assert seen.read_text() == "origin/way/frontier"
    git(clone, "switch", "-q", "main")
    assert run(clone, "41", "plain") == 0
    assert seen.read_text() == "unset"


def test_a_check_base_the_person_set_is_kept(clone, tmp_path, monkeypatch):
    monkeypatch.setenv("CHECK_BASE", "")
    way_branch(clone, tmp_path)
    seen = clone.parent / "check-base"
    hook = clone / ".git" / "hooks" / "pre-push"
    hook.write_text(f'#!/bin/sh\nprintf "%s" "${{CHECK_BASE-unset}}" > "{seen}"\n')
    hook.chmod(0o755)
    assert run_from(clone, "way/frontier") == 0
    assert seen.read_text() == ""


def test_a_base_that_is_not_on_origin_is_refused_before_any_branch(clone, capsys):
    assert run_from(clone, "way/missing") == 2
    err = capsys.readouterr().err
    assert "way/missing" in err and "origin" in err
    assert git(clone, "branch", "--list") == "* main"


@pytest.mark.parametrize("base", ["", "-x", "--upload-pack=touch", "a..b", "a b", "HEAD~1",
                                  "refs/heads/main", "origin/main"])
def test_a_base_that_is_not_a_plain_branch_name_is_refused(clone, base, capsys):
    assert run_from(clone, base) == 2
    assert "BASE" in capsys.readouterr().err
    assert git(clone, "branch", "--list") == "* main"


SHOW_BASE = "import json, sys; print(json.dumps(sys.argv[1:]))"


@pytestmark_make
@pytest.mark.parametrize("words, base", [((), "main"), (("BASE=way/frontier",), "way/frontier"),
                                         (("BASE=-x",), "-x")])
def test_make_start_hands_base_to_the_script_with_main_as_the_default(tmp_path, words, base):
    done = make(tmp_path, "ISSUE=40", "NAME=f3", "STEP=P7-S9", *words)
    assert done.returncode == 0, done.stderr
    assert f"--base={base}" in json.loads(done.stdout.splitlines()[0])[0]


@pytestmark_make
def test_make_start_reads_base_only_from_the_command_line(tmp_path):
    import os
    done = make(tmp_path, "ISSUE=40", "NAME=f3", "STEP=P7-S9",
                env={**os.environ, "BASE": "way/frontier"})
    assert done.returncode == 0, done.stderr
    assert "--base=main" in json.loads(done.stdout.splitlines()[0])[0]


def test_start_with_no_step_makes_a_commit_without_a_step_line(project):
    start_work.start(project, "29", "no-step", None)
    assert git(project, "log", "-1", "--format=%B") == "Start #29"



# Issue #407: on a person's board `make start` moves the card itself, after the push, with the
# person's gh (board_personal.py). start_work.py itself still asks GitHub nothing.

@pytestmark_make
def test_make_start_moves_a_personal_card_after_the_script(tmp_path):
    done = make(tmp_path, "ISSUE=29", "NAME=x", "STEP=P7-S9")
    assert done.returncode == 0, done.stderr
    first, second, third = [json.loads(line)[0] for line in done.stdout.splitlines()]
    assert first[1].endswith("start_work.py") and second[1].endswith("board_personal.py")
    assert second[2:] == ["card", "--issue=29"]
    # Issue #410: then the issue is assigned to the person, best effort (issue_assignees.py).
    assert third[1].endswith("issue_assignees.py") and third[2:] == ["assign", "--issue=29"]


@pytestmark_make
def test_a_failed_assign_after_the_push_does_not_fail_make_start(tmp_path):
    # Issue #410: best effort, as the push is done already.
    fail_assign = SHOW + "; sys.exit(1 if sys.argv[1].endswith('issue_assignees.py') else 0)"
    done = make(tmp_path, "ISSUE=29", "NAME=x", "STEP=P7-S9", script=fail_assign)
    assert done.returncode == 0, done.stderr
    assert len(done.stdout.splitlines()) == 3


@pytestmark_make
def test_a_refused_start_moves_no_card(tmp_path):
    done = make(tmp_path, "ISSUE=29", "NAME=x", script=SHOW + "; sys.exit(2)")
    assert done.returncode != 0
    assert len(done.stdout.splitlines()) == 1
