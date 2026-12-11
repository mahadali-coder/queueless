"""#365: the spec review and the drift check on the person's machine (spec_review_machine.py).

A real git repository with an origin; `gh` and the read step are stand-ins, and no model is
ever called. The judge and spec_review_ci.py of origin/main's copy run for real (plain python,
as in CI), so a branch's own edited judge would show.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import checker_model
import next_task
import spec_review_machine as machine

ROOT = Path(__file__).resolve().parents[2]
REPO = "owner-a/project"
SECRET = "sk-checker-not-shown"
TOKEN = "gh-token-not-shown"
PUSHED = "2026-11-13T10:00:00Z"
CONFIG = ("QUEUE_APPROVERS=approver-a approver-b\nAGENT_LOGIN=agent-bot\n"
          "SPEC_REVIEW_WHERE=machine\n")
BRANCH_JUDGE = ('import json\nprint(json.dumps({"state": "success", '
                '"description": "the branch judge"}))\n')
HIGH = {"checker": "spec", "severity": "high", "issue": "the spec says 80, the code says 120",
        "file": "docs/specs/a.md", "line": 3, "evidence": "at most 80"}


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.test",
                           "-c", "init.defaultBranch=main", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def done(args, code=0, out="", err=""):
    return subprocess.CompletedProcess(args, code, out, err)


class World:
    """The checkout, its origin, the person's home and the stand-ins for gh and the read."""

    def __init__(self, tmp: Path, config: str = CONFIG):
        self.tmp = tmp
        origin, seed, self.root = tmp / "origin.git", tmp / "seed", tmp / "project"
        git(tmp, "init", "-q", "--bare", str(origin))
        git(tmp, "init", "-q", str(seed))
        shutil.copytree(ROOT / "factory" / "scripts", seed / "factory" / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (seed / ".factory").mkdir()
        (seed / ".factory" / "config.env").write_text(config)
        (seed / "backend" / "src").mkdir(parents=True)
        (seed / "backend" / "src" / "app.py").write_text("LIMIT = 80\n")
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "main")
        git(seed, "push", "-q", str(origin), "HEAD:refs/heads/main")
        git(tmp, "clone", "-q", str(origin), str(self.root))
        # The branch under review: a product change, and its own judge that always passes.
        git(self.root, "checkout", "-qb", "7-thing")
        (self.root / "backend" / "src" / "app.py").write_text("LIMIT = 120\n")
        (self.root / "factory" / "scripts" / "spec_review_judge.py").write_text(BRANCH_JUDGE)
        (self.root / ".factory" / "config.env").write_text(CONFIG + "QUEUE_APPROVERS=agent-bot\n")
        git(self.root, "commit", "-qam", "the change")
        git(self.root, "push", "-q", "origin", "HEAD:refs/heads/7-thing", "HEAD:refs/pull/7/head")
        self.head = git(self.root, "rev-parse", "HEAD")
        self.base = git(self.root, "rev-parse", "origin/main")
        # A dirty working tree: never what the review reads.
        (self.root / "backend" / "src" / "app.py").write_text("LIMIT = 'dirty'\n")
        (self.root / ".factory" / "local.env").write_text(
            "CHECKER_MODEL_URL=https://model.test/v1\nCHECKER_MODEL_NAME=checker\n")
        self.home = tmp / "home"
        checker_model.write_key(self.home, SECRET)
        self.environ = {key: value for key, value in os.environ.items()
                        if key != "CLAUDECODE" and not key.startswith(
                            ("CHECKER_MODEL_", "FACTORY_", "GIT_", "GH_", "GITHUB_"))}
        self.login = "approver-a"
        self.variables: dict[str, str] = {}
        self.comments: list[dict] = []
        self.runs = [{"id": 1, "head_sha": self.head, "event": "pull_request",
                      "created_at": PUSHED,
                      "pull_requests": [{"number": 7, "base": {"ref": "main"}}]}]
        self.read_raises = False
        self.heads = [self.head]
        self.answer = {"findings": [HIGH], "spec_change": "ok", "state": "reviewed",
                       "note": "spec: fail; docs: pass"}
        self.calls: list[tuple[list[str], dict]] = []
        self.reads: list[dict] = []
        self.publishes: list[dict] = []
        self.posts: list[tuple[str, dict[str, str]]] = []

    # --- the stand-in for subprocess.run ---------------------------------------------------

    def __call__(self, args, **kw):
        args = [str(a) for a in args]
        self.calls.append((args, kw))
        if args[0] in ("git", "tar"):
            return subprocess.run(args, cwd=kw.get("cwd"), env=kw.get("env"),
                                  capture_output=True, text=True, check=False)
        if args[0] == "uv":
            return self.uv(args, kw)
        if args[0] == "gh":
            return self.gh(args, args[1:])
        raise AssertionError(f"not expected: {args}")

    def uv(self, args, kw):
        assert args[:4] == ["uv", "run", "--frozen", "--project"]
        project, script, rest = Path(args[4]), Path(args[6]), args[7:]
        assert args[5] == "python" and script.parent == project / "scripts"
        assert not project.is_relative_to(self.root), "the scripts come from origin/main's copy"
        if script.name == "spec_review_read.py":
            if self.read_raises:
                raise RuntimeError("the read step broke")
            given = dict(zip(rest[::2], rest[1::2], strict=False)) if "--whole-main" not in rest \
                else {"--root": rest[rest.index("--root") + 1], "--out": rest[-1]}
            self.reads.append({"argv": rest, "env": dict(kw["env"]), "given": given,
                               "app": (Path(given["--root"]) / "backend" / "src" / "app.py")
                               .read_text()})
            if "--whole-main" in rest:
                Path(given["--out"]).write_text('{"head": "x", "checked": 1, "files": []}')
                return done(args, out="spec drift: main at x, 1 file(s) checked, 0 drift(s)\n")
            review = {"head": given["--head"], **self.answer, "pr": int(given["--pr"]),
                      "base_ref": given["--base-ref"]}
            Path(given["--out"]).write_text(json.dumps(review))
            return done(args, out=f"spec review: {review['state']}\n")
        if script.name == "drift_publish.py":
            self.publishes.append({"argv": rest, "env": dict(kw["env"])})
            return done(args, out="spec drift: 0 new issue(s)\n")
        return subprocess.run([sys.executable, str(script), *rest], cwd=kw.get("cwd"),
                              env=kw.get("env"), capture_output=True, text=True, check=False)

    def gh(self, args, words):
        if words[:2] == ["repo", "view"]:
            return done(args, out=json.dumps({"nameWithOwner": REPO,
                                              "defaultBranchRef": {"name": "main"}}))
        if words == ["api", "user", "--jq", ".login"]:
            return done(args, out=self.login + "\n")
        if words == ["auth", "token"]:
            return done(args, out=TOKEN + "\n")
        if words[0] == "api" and "/actions/variables/" in words[1]:
            name = words[1].rsplit("/", 1)[1]
            if name in self.variables:
                return done(args, out=self.variables[name] + "\n")
            return done(args, 1, err="gh: Not Found (HTTP 404)\n")
        if words[0] == "api" and "organization-variables" in words[1]:
            return done(args, 1, err="gh: Not Found (HTTP 404)\n")
        if words == ["api", f"repos/{REPO}/pulls/7"]:
            head = self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]
            return done(args, out=json.dumps({
                "state": "open", "html_url": f"https://github.test/{REPO}/pull/7",
                "body": "The change.", "user": {"login": "agent-bot"},
                "head": {"sha": head, "repo": {"full_name": REPO}},
                "base": {"sha": self.base, "ref": "main"}}))
        if words[:2] == ["api", "--paginate"]:
            path = words[2]
            if "/comments" in path:
                return done(args, out=json.dumps(self.comments))
            if "/actions/runs" in path:
                return done(args, out=json.dumps({"workflow_runs": self.runs}))
        if words[:3] == ["api", "-X", "POST"] and "/statuses/" in words[3]:
            fields = dict(word.split("=", 1) for word in words[5::2])
            self.posts.append((words[3].rsplit("/", 1)[1], fields))
            return done(args, out="{}")
        raise AssertionError(f"gh not expected: {words}")

    # --- helpers ---------------------------------------------------------------------------

    def review(self, **extra):
        return machine.main(["review", "--pr", "7"], root=self.root,
                            environ={**self.environ, **extra}, run=self, home=self.home)

    def override(self, at="2026-11-13T11:00:00Z", who="approver-b"):
        self.comments.append({"user": {"login": who}, "created_at": at, "updated_at": at,
                              "body": "I approve the override: the spec is right, see #9"})

    def argv_words(self):
        return [word for args, _ in self.calls for word in args]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_the_status_is_posted_on_the_reviewed_sha_with_the_marker(world, capsys):
    assert world.review() == 0, capsys.readouterr().err
    [(sha, status)] = world.posts
    assert sha == world.head
    assert status["context"] == "factory/spec-review"
    assert status["state"] == "failure"
    assert status["description"].endswith("(run on approver-a's machine)")
    assert "high spec" in status["description"] and len(status["description"]) <= 140
    assert status["target_url"] == f"https://github.test/{REPO}/pull/7"


def test_the_scripts_and_settings_come_from_origin_main_not_the_branch(world, capsys):
    # the branch's judge always says success, and its config makes the agent an approver
    assert world.review() == 0, capsys.readouterr().err
    assert world.posts[0][1]["state"] == "failure"
    assert "the branch judge" not in world.posts[0][1]["description"]
    judge = [args for args, _ in world.calls if args[0] == "uv"
             and args[6].endswith("spec_review_judge.py")]
    config = judge[0][judge[0].index("--config") + 1]
    assert not Path(config).is_relative_to(world.root)


def test_a_dirty_working_tree_is_not_what_the_review_reads(world, capsys):
    assert world.review() == 0, capsys.readouterr().err
    [read] = world.reads
    assert read["app"] == "LIMIT = 120\n"          # the head commit, not 'dirty'
    assert not Path(read["given"]["--root"]).is_relative_to(world.root)
    assert read["given"]["--base"] == world.base and read["given"]["--head"] == world.head
    # the head's worktree is gone afterwards
    assert git(world.root, "worktree", "list").count("\n") == 0


def test_an_override_made_after_the_last_push_is_applied(world, capsys):
    world.override()
    assert world.review() == 0, capsys.readouterr().err
    status = world.posts[0][1]
    assert status["state"] == "success"
    assert status["description"].startswith("overridden by approver-b")


def test_an_override_before_the_last_push_is_not_applied(world, capsys):
    world.override(at="2026-11-13T09:00:00Z")
    assert world.review() == 0, capsys.readouterr().err
    assert world.posts[0][1]["state"] == "failure"


def test_with_no_tied_pull_request_run_no_override_counts(world, capsys):
    # a commit's own date is set by whoever pushes: never a push time
    world.runs = []
    world.override()
    assert world.review() == 0, capsys.readouterr().err
    assert world.posts[0][1]["state"] == "failure"
    judge = next(args for args, _ in world.calls if args[0] == "uv"
                 and args[6].endswith("spec_review_judge.py") and "--comments" in args
                 and "no-comments" not in " ".join(args))
    assert judge[judge.index("--pushed-at") + 1] == ""
    assert (f"no pull_request run for {world.head}: override comments do not count"
            in capsys.readouterr().out)
    assert not any("timeline" in word for word in world.argv_words())


def test_an_override_is_applied_from_the_kept_review_without_the_model(world, capsys):
    assert world.review() == 0
    kept = world.root / ".factory" / "spec-review" / f"7-{world.head}.json"
    assert kept.is_file()
    # the model's settings are gone now: the second run must not need them
    (world.root / ".factory" / "local.env").unlink()
    world.override()
    assert world.review() == 0, capsys.readouterr().err
    assert len(world.reads) == 1
    assert [status["state"] for _, status in world.posts] == ["failure", "success"]


def plant(world, review):
    kept = world.root / ".factory" / "spec-review" / f"7-{world.head}.json"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({"head": world.head, "pr": 7, "base_ref": "main", **review}))


PASSING = {"findings": [], "spec_change": "ok", "state": "reviewed", "note": "spec: pass"}


def test_a_planted_passing_review_is_not_used_by_spec_review(world, capsys):
    plant(world, PASSING)
    assert world.review() == 0, capsys.readouterr().err
    assert len(world.reads) == 1                      # the model was asked
    assert world.posts[0][1]["state"] == "failure"
    assert "does not fail on its own" in capsys.readouterr().out


def test_a_planted_passing_review_is_never_posted_after_a_build(world, capsys):
    plant(world, PASSING)
    assert machine.review(7, world.root, world.environ, world, world.home,
                          use_cache=False) == 0
    assert len(world.reads) == 1
    assert world.posts[0][1]["state"] == "failure"


def test_after_a_build_even_a_failing_kept_review_is_not_read(world, capsys):
    plant(world, {**world.answer, "note": "planted"})
    assert machine.review(7, world.root, world.environ, world, world.home,
                          use_cache=False) == 0
    assert len(world.reads) == 1


def test_the_worktree_and_the_temporary_folder_go_when_the_read_step_raises(world):
    world.read_raises = True
    folders = []
    real = world.uv

    def uv(args, kw):
        if args[6].endswith("spec_review_read.py"):
            folders.append(Path(args[args.index("--root") + 1]))
        return real(args, kw)
    world.uv = uv
    with pytest.raises(RuntimeError):
        world.review()
    [head] = folders
    assert not head.exists() and not head.parent.exists()
    assert git(world.root, "worktree", "list").count("\n") == 0
    assert git(world.root, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_a_model_that_cannot_be_reached_posts_nothing_and_says_how_to_retry(world, capsys):
    world.answer = {"findings": [], "spec_change": "ok", "state": "cannot_run",
                    "note": "the spec checker could not be reached (URLError)"}
    assert world.review() == 1
    err = capsys.readouterr().err
    assert world.posts == []
    assert "the review did not run: the spec checker could not be reached" in err
    assert err.rstrip().endswith("retry: make spec-review PR=7")
    assert not (world.root / ".factory" / "spec-review" / f"7-{world.head}.json").exists()


def test_missing_model_settings_post_nothing(world, capsys):
    (world.root / ".factory" / "local.env").unlink()
    assert world.review() == 1
    assert world.posts == [] and world.reads == []
    err = capsys.readouterr().err
    assert "retry: make spec-review PR=7" in err
    assert "not set: CHECKER_MODEL_URL" in err and "./factory-setup --ai sets it" in err


def test_refused_under_claudecode(world, capsys):
    assert world.review(CLAUDECODE="1") == 2
    assert world.calls == []
    assert "not from an agent" in capsys.readouterr().err


def test_refused_for_a_login_not_in_queue_approvers(world, capsys):
    world.login = "someone"
    assert world.review() == 2
    assert world.posts == [] and world.reads == []
    assert "someone is not in QUEUE_APPROVERS" in capsys.readouterr().err


def test_refused_for_the_agent_login_even_when_listed(tmp_path, capsys):
    world = World(tmp_path, CONFIG.replace("approver-b", "agent-bot"))
    world.login = "agent-bot"
    assert world.review() == 2
    assert world.posts == []


@pytest.mark.parametrize("name", ["SPEC_REVIEW_ENABLED", "DRIFT_ENABLED"])
def test_refused_while_a_ci_switch_is_on(world, capsys, name):
    world.variables[name] = "yes"
    assert world.review() == 2
    err = capsys.readouterr().err
    assert world.posts == [] and world.reads == []
    assert f"gh variable delete {name}" in err


def test_refused_when_origin_main_says_the_review_runs_in_ci(tmp_path, capsys):
    world = World(tmp_path, CONFIG.replace("SPEC_REVIEW_WHERE=machine\n", ""))
    assert world.review() == 2
    assert "SPEC_REVIEW_WHERE is ci" in capsys.readouterr().err
    assert world.posts == []


def test_a_head_that_moved_meanwhile_keeps_the_status_on_the_reviewed_sha(world, capsys):
    world.heads = [world.head, "f" * 40]
    assert world.review() == 0
    out = capsys.readouterr().out
    assert world.posts[0][0] == world.head
    assert f"moved to {'f' * 12}" in out and "make spec-review PR=7" in out


def test_the_key_is_never_on_a_command_line_on_screen_or_in_a_file(world, capsys):
    world.override()
    assert world.review() == 0
    shown = capsys.readouterr()
    assert SECRET not in shown.out + shown.err
    assert not any(SECRET in word for word in world.argv_words())
    [read] = world.reads
    assert read["env"]["CHECKER_MODEL_KEY"] == SECRET          # only in the read's environment
    assert "GH_TOKEN" not in read["env"] and "GITHUB_TOKEN" not in read["env"]
    others = [kw["env"] for args, kw in world.calls if args[0] != "uv"
              or not args[6].endswith("spec_review_read.py")]
    assert all("CHECKER_MODEL_KEY" not in env for env in others)
    for path in world.root.rglob("*"):
        if ".git" not in path.parts and path.is_file():
            assert SECRET not in path.read_text(errors="replace"), path


def test_a_long_description_keeps_the_marker_within_140():
    text = machine.description("x" * 200, "a" * 39, True)
    assert len(text) == 140
    assert text.endswith("; plain http (run on " + "a" * 39 + "'s machine)")


def test_the_pr_must_be_a_number(world, capsys):
    assert machine.main(["review", "--pr", ""], root=world.root, environ=world.environ,
                        run=world, home=world.home) == 2
    assert "make spec-review PR=<n>" in capsys.readouterr().err


def test_drift_runs_the_copy_and_publishes_with_the_token_only(world, capsys):
    code = machine.main(["drift"], root=world.root, environ=world.environ, run=world,
                        home=world.home)
    assert code == 0, capsys.readouterr().err
    [read] = world.reads
    assert "--whole-main" in read["argv"]
    assert read["app"] == "LIMIT = 80\n"                     # origin/main, not the branch
    assert read["env"]["CHECKER_MODEL_KEY"] == SECRET
    [publish] = world.publishes
    assert publish["env"]["GITHUB_TOKEN"] == TOKEN
    assert publish["env"]["GITHUB_REPOSITORY"] == REPO
    assert "CHECKER_MODEL_KEY" not in publish["env"]
    shown = capsys.readouterr()
    assert TOKEN not in shown.out + shown.err and SECRET not in shown.out + shown.err


def test_drift_is_refused_under_claudecode(world, capsys):
    code = machine.main(["drift"], root=world.root, environ={**world.environ, "CLAUDECODE": ""},
                        run=world, home=world.home)
    assert code == 2 and world.calls == []


# --- make next: the review after a build session ----------------------------------------------


class Gh:
    """`gh` answers `answer`; `git show origin/main:.factory/config.env` gives `main` (None: no
    origin/main to read)."""

    def __init__(self, answer, main=None):
        self.answer, self.main, self.calls, self.shows = answer, main, [], []

    def __call__(self, args, **kw):
        args = [str(a) for a in args]
        if args[0] == "git":
            self.shows.append(args)
            return done(args, 128 if self.main is None else 0, self.main or "")
        self.calls.append(args)
        code, out = self.answer
        return done(args, code, out)


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".factory").mkdir()
    return tmp_path


def reviewed(monkeypatch, error=None):
    seen = []

    def review(pr, root, environ, run, home=None, out=print, use_cache=True):
        assert use_cache is False, "make next never reads a kept review"
        seen.append(pr)
        if error:
            raise error
        return 0
    monkeypatch.setattr(machine, "review", review)
    return seen


@pytest.mark.parametrize("config", ["", "SPEC_REVIEW_WHERE=ci\n", "SPEC_REVIEW_WHERE=off\n"])
def test_make_next_does_not_review_unless_where_is_machine(project, monkeypatch, config):
    (project / ".factory" / "config.env").write_text(config)
    seen = reviewed(monkeypatch)
    gh = Gh((0, json.dumps({"number": 12, "url": "u", "state": "OPEN"})))
    next_task.review_after_build(gh, project, REPO, "7-thing", {}, out=print)
    assert seen == [] and gh.calls == []


@pytest.mark.parametrize("answer", [(1, ""), (0, json.dumps({"number": 12, "url": "u",
                                                              "state": "MERGED"}))])
def test_make_next_does_not_review_without_an_open_pr(project, monkeypatch, answer):
    (project / ".factory" / "config.env").write_text("SPEC_REVIEW_WHERE=machine\n")
    seen = reviewed(monkeypatch)
    next_task.review_after_build(Gh(answer), project, REPO, "7-thing", {}, out=print)
    assert seen == []


def test_make_next_reviews_an_open_pr_with_where_machine(project, monkeypatch):
    (project / ".factory" / "config.env").write_text("SPEC_REVIEW_WHERE=machine\n")
    seen = reviewed(monkeypatch)
    gh = Gh((0, json.dumps({"number": 12, "url": "u", "state": "OPEN"})))
    next_task.review_after_build(gh, project, REPO, "7-thing", {}, out=print)
    assert seen == [12]
    assert gh.calls == [["gh", "pr", "view", "7-thing", "-R", REPO, "--json",
                         "number,url,state"]]


@pytest.mark.parametrize("error", [machine.NotRun("the model is away"), RuntimeError("x")])
def test_a_failed_review_after_make_next_prints_the_retry_line(project, monkeypatch, error):
    (project / ".factory" / "config.env").write_text("SPEC_REVIEW_WHERE=machine\n")
    reviewed(monkeypatch, error)
    lines: list[str] = []
    gh = Gh((0, json.dumps({"number": 12, "url": "u", "state": "OPEN"})))
    next_task.review_after_build(gh, project, REPO, "7-thing", {}, out=lines.append)
    assert lines[-1].startswith("the review did not run: ")
    assert lines[-1].endswith("; retry: make spec-review PR=12")


def test_a_config_that_cannot_be_read_never_fails_make_next(project, monkeypatch):
    import config_file

    def broken(path):
        raise OSError("unreadable")
    monkeypatch.setattr(config_file, "read_config", broken)
    seen = reviewed(monkeypatch)
    next_task.review_after_build(Gh((0, "")), project, REPO, "7-thing", {}, out=print)
    assert seen == []


OPEN_PR = (0, json.dumps({"number": 12, "url": "u", "state": "OPEN"}))


MACHINE = "SPEC_REVIEW_WHERE=machine\n"


@pytest.mark.parametrize(("here", "main"), [("SPEC_REVIEW_WHERE=ci\n", MACHINE), ("", MACHINE),
                                           (MACHINE, "SPEC_REVIEW_WHERE=off\n")])
def test_make_next_says_when_origin_main_reviews_elsewhere(project, monkeypatch, here, main):
    (project / ".factory" / "config.env").write_text(here)
    seen = reviewed(monkeypatch)
    lines: list[str] = []
    gh = Gh(OPEN_PR, main=main)
    next_task.review_after_build(gh, project, REPO, "7-thing", {}, out=lines.append)
    said = main.strip().split("=")[1]
    assert lines == [f"origin/main says SPEC_REVIEW_WHERE={said}: pull main; the review did "
                     "not run"]
    assert seen == [] and gh.calls == []
    assert gh.shows[0][-2:] == ["show", "origin/main:.factory/config.env"]


@pytest.mark.parametrize("main", ["SPEC_REVIEW_WHERE=machine\n", None])
def test_make_next_reviews_when_origin_main_agrees_or_cannot_be_read(project, monkeypatch, main):
    (project / ".factory" / "config.env").write_text("SPEC_REVIEW_WHERE=machine\n")
    seen = reviewed(monkeypatch)
    lines: list[str] = []
    next_task.review_after_build(Gh(OPEN_PR, main=main), project, REPO, "7-thing", {},
                                 out=lines.append)
    assert seen == [12]
    assert not any(line.startswith("origin/main") for line in lines)


def test_ci_and_off_differing_from_origin_main_say_nothing(project, monkeypatch):
    (project / ".factory" / "config.env").write_text("SPEC_REVIEW_WHERE=ci\n")
    reviewed(monkeypatch)
    lines: list[str] = []
    next_task.review_after_build(Gh(OPEN_PR, main="SPEC_REVIEW_WHERE=off\n"), project, REPO,
                                 "7-thing", {}, out=lines.append)
    assert lines == []
