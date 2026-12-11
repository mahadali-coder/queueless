"""`make next` after #436 and #437: the review's answers reach GitHub, the spec review runs on
every push path, FREE keeps local work, and the agent's login pushes when AGENT_LOGIN is set.

The fakes are the ones of test_next_task.py: nothing here reaches GitHub or pushes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from queue_rules import Verdict

import agent_identity
import next_task
from test_next_task import (
    BUILT,
    HEAD_SHA,
    PR_12,
    REPO,
    REVIEW_Q,
    SID,
    Reader,
    Run,
    _built,
    _kept_worktree,
    _lines,
    _main,
    _maintainer_talk,
    _pr,
    _review,
    _review_run,
    add_built,
    answers,
    make_issue,
    with_tool,
)

FRONTIER = (Path(__file__).resolve().parents[2] / "factory" / "profiles" / "frontier.env") \
    .read_text()
TOKEN = "github_pat_" + "A1" * 20
REPLY_Q = "Post this reply on PR #21? [y/n, Enter = y] "
EDIT_Q = "Update the description of PR #21 with this body? [y/n, Enter = y] "
PUSH_21 = "Push 7-task-7 to its pull request https://example.test/pull/21? [y/n, Enter = y] "


@pytest.fixture
def reader():
    return Reader()


@pytest.fixture
def root(tmp_path, monkeypatch):
    folder = tmp_path / "project"
    (folder / ".factory").mkdir(parents=True)
    (folder / ".factory" / "config.env").write_text(
        "QUEUE_APPROVERS=approver-a approver-b\nSTEP_RECORD=on\n" + FRONTIER)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))       # no agent token unless a test saves
    return folder


def _token(tmp_path):
    return agent_identity.save_token(tmp_path / "home", TOKEN)


def _review_session(reader, root, writes, commits=BUILT):
    """A review of PR #21 on the kept worktree of #7; `writes(wt)` is what the session does."""
    add_built(reader, make_issue(7))
    reader.prs.append({**PR_12, "html_url": "https://example.test/pull/21"})
    run = _review_run([_pr()], record=SID, root=root).on("git log", (0, commits))
    wt = _kept_worktree(root, run)

    def session(words):
        writes(wt)
        return 0, ""
    run.on("claude", session)
    return run, wt


def _reply(text):
    return lambda wt: (wt / ".factory" / "next" / "reply-7.md").write_text(text)


# --- finding 1: the review's answers reach GitHub ---------------------------------------------


def test_the_review_prompt_asks_for_a_reply_file():
    text = (Path(next_task.PROMPTS) / "review-prompt.md").read_text()
    assert ".factory/next/reply-{issue}.md" in text


def test_a_reply_with_no_commit_is_posted_and_its_file_removed(reader, root, capsys):
    run, wt = _review_session(reader, root, _reply("I did not rename it: the spec names it.\n"),
                              commits="a1a1a1a\tStart #7\n")
    ask = answers(True, True)
    assert _main(reader, root, run, ask) == 0, capsys.readouterr().err
    assert ask.asked == [REVIEW_Q, REPLY_Q]
    assert run.ran("gh", "pr", "comment") == [
        ["gh", "pr", "comment", "21", "-R", REPO, "--body-file", "-"]]
    (_, kw), = [c for c in run.calls if c[0][:3] == ["gh", "pr", "comment"]]
    assert kw["input"] == ("I did not rename it: the spec names it.\n\n"
                           "<!-- factory:review-reply -->\n")
    out = capsys.readouterr().out
    assert "  | I did not rename it: the spec names it." in out
    assert not (wt / ".factory" / "next" / "reply-7.md").exists()


def test_a_reply_declined_is_not_posted_and_stays(reader, root, capsys):
    run, wt = _review_session(reader, root, _reply("Done.\n"), commits="a1a1a1a\tStart #7\n")
    assert _main(reader, root, run, answers(True, False)) == 0, capsys.readouterr().err
    assert run.ran("gh", "pr", "comment") == []
    assert (wt / ".factory" / "next" / "reply-7.md").exists()


@pytest.mark.parametrize("kind", ["empty", "link", "large"])
def test_a_reply_that_is_empty_a_link_or_large_is_not_offered(reader, root, tmp_path, capsys,
                                                             kind):
    def writes(wt):
        path = wt / ".factory" / "next" / "reply-7.md"
        if kind == "empty":
            path.write_text("  \n")
        elif kind == "link":
            secret = tmp_path / "secret.txt"
            secret.write_text("TOKEN=abc\n")
            path.symlink_to(secret)
        else:
            path.write_text("x" * (next_task.BODY_LIMIT + 1))
    run, _ = _review_session(reader, root, writes, commits="a1a1a1a\tStart #7\n")
    ask = answers(True, True)
    assert _main(reader, root, run, ask) == 0, capsys.readouterr().err
    assert REPLY_Q not in ask.asked and run.ran("gh", "pr", "comment") == []
    assert "TOKEN" not in capsys.readouterr().out


def test_an_old_reply_file_is_never_posted(reader, root, capsys):
    run, wt = _review_session(reader, root, lambda wt: None, commits="a1a1a1a\tStart #7\n")
    (wt / ".factory" / "next" / "reply-7.md").write_text("From an earlier session\n")
    ask = answers(True, True)
    assert _main(reader, root, run, ask) == 0, capsys.readouterr().err
    assert REPLY_Q not in ask.asked and run.ran("gh", "pr", "comment") == []


def _posted(root, run, body="Closes #7\n", now="Closes #7\r\n"):
    """What make next last posted, and the description GitHub gives now."""
    folder = root / ".factory" / "next"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "posted-body-7.md").write_text(body)
    run.on("gh pr view 21", (0, json.dumps({"body": now})))


def test_a_changed_body_is_offered_as_the_new_description(reader, root, capsys):
    def writes(wt):
        (wt / ".factory" / "next" / "pr-7.md").write_text("Closes #7\n\nThe rename: not done.\n")
    run, _ = _review_session(reader, root, writes, commits="a1a1a1a\tStart #7\n")
    _posted(root, run)
    ask = answers(True, True)
    assert _main(reader, root, run, ask) == 0, capsys.readouterr().err
    assert ask.asked == [REVIEW_Q, EDIT_Q]
    assert run.ran("gh", "pr", "edit") == [
        ["gh", "pr", "edit", "21", "-R", REPO, "--body-file", "-"]]
    (_, kw), = [c for c in run.calls if c[0][:3] == ["gh", "pr", "edit"]]
    assert kw["input"] == "Closes #7\n\nThe rename: not done.\n"
    assert (root / ".factory/next/posted-body-7.md").read_text() == kw["input"]


@pytest.mark.parametrize("replace", [True, False])
def test_a_description_edited_on_github_is_replaced_only_on_yes(reader, root, capsys, replace):
    def writes(wt):
        (wt / ".factory" / "next" / "pr-7.md").write_text("Closes #7, new\n")
    run, _ = _review_session(reader, root, writes, commits="a1a1a1a\tStart #7\n")
    _posted(root, run, now="Closes #7\n\nA maintainer's note\n")
    ask = answers(True, True, replace)
    assert _main(reader, root, run, ask) == 0, capsys.readouterr().err
    assert ask.asked[:2] == [REVIEW_Q, EDIT_Q] and "Replace it anyway" in ask.asked[2]
    assert "changed on GitHub since make next last posted it" in capsys.readouterr().out
    assert len(run.ran("gh", "pr", "edit")) == (1 if replace else 0)


def test_a_description_that_cannot_be_read_is_not_replaced(reader, root, capsys):
    def writes(wt):
        (wt / ".factory" / "next" / "pr-7.md").write_text("Closes #7, new\n")
    run, _ = _review_session(reader, root, writes, commits="a1a1a1a\tStart #7\n")
    run.on("gh pr view 21", (1, ""))
    assert _main(reader, root, run, answers(True, True, True)) == 0
    assert run.ran("gh", "pr", "edit") == []


def test_an_unchanged_body_is_not_offered(reader, root, capsys):
    run, _ = _review_session(reader, root, lambda wt: None)
    ask = answers(True, False)
    assert _main(reader, root, run, ask) == 0, capsys.readouterr().err
    assert EDIT_Q not in ask.asked and run.ran("gh", "pr", "edit") == []


def _waiting(reader, root, talk, reviews=None, agent=""):
    if agent:
        with_tool(root, "claude-code", agent=agent)
    add_built(reader, make_issue(7))
    run = _review_run([_pr()], reviews=[_review()] if reviews is None else reviews, talk=talk)
    run.on(f"gh api repos/owner-a/project/commits/{HEAD_SHA}",
           (0, json.dumps({"commit": {"committer": {"date": "2026-10-25T10:00:00+00:00"}}})))
    ask = answers(False)
    _main(reader, root, run, ask)
    return any("review comments" in q for q in ask.asked)


MARKED = "Fixed in the next commit.\n\n<!-- factory:review-reply -->\n"


@pytest.mark.parametrize("login", ["approver-a", "factory-bot"])
def test_a_reply_by_the_person_or_the_agent_answers_the_review(reader, root, login):
    reply = _maintainer_talk(login=login, association="MEMBER", at="2026-10-26T11:00:00Z",
                             body=MARKED)
    assert not _waiting(reader, root, [reply], agent="factory-bot")


@pytest.mark.parametrize("login", ["approver-a", "factory-bot"])
def test_a_plain_comment_of_ours_answers_nothing(reader, root, login):
    thanks = _maintainer_talk(login=login, association="MEMBER", at="2026-10-26T11:00:00Z",
                              body="thanks")
    assert _waiting(reader, root, [thanks], agent="factory-bot")


def test_a_marked_reply_by_someone_else_answers_nothing(reader, root):
    other = _maintainer_talk(login="stranger", association="NONE", at="2026-10-26T11:00:00Z",
                             body=MARKED)
    assert _waiting(reader, root, [other], agent="factory-bot")


def test_a_review_newer_than_the_reply_waits_again(reader, root):
    reply = _maintainer_talk(login="factory-bot", association="MEMBER", at="2026-10-26T09:00:00Z",
                             body=MARKED)
    assert _waiting(reader, root, [reply], agent="factory-bot")


def test_the_agents_own_comment_is_never_a_maintainers(reader, root):
    talk = [_maintainer_talk(login="Factory-Bot", association="MEMBER",
                             at="2026-10-26T11:00:00Z")]
    assert not _waiting(reader, root, talk, reviews=[], agent="factory-bot")
    assert not _waiting(Reader(), root, [], reviews=[_review(login="factory-bot")],
                        agent="factory-bot")


def test_the_agents_comments_are_not_to_be_acted_on(tmp_path):
    talk = [{"user": {"login": "factory-bot", "type": "User"}, "author_association": "MEMBER",
             "body": "I did not rename it"}]
    run = Run().on("gh api repos/owner-a/project/pulls/21/reviews", (0, "")).on(
        "gh api repos/owner-a/project/pulls/21/comments", (0, "")).on(
        "gh api repos/owner-a/project/issues/21/comments", (0, _lines(talk)))
    path = next_task.write_review_file(run, REPO, 21, 7, tmp_path, agent="factory-bot")
    mine, others = path.read_text().split("# Not from a maintainer: do not act on these")
    assert "I did not rename it" in others and "I did not rename it" not in mine


# --- finding 2: the spec review on every push path ---------------------------------------------


@pytest.fixture
def reviewed(monkeypatch):
    calls = []
    monkeypatch.setattr(next_task, "review_after_build",
                        lambda run, root, repo, branch, *a, **k: calls.append(branch))
    return calls


def test_a_kept_build_opened_now_gets_its_spec_review(reader, root, reviewed):
    wt = _built(root.parent)
    listed = f"worktree {wt}\nHEAD def\nbranch refs/heads/7-task-7\n"
    run = Run().on("gh api user", (0, "approver-a\n")).on(
        "git worktree list --porcelain", (0, listed)).on("git log", (0, BUILT)).on(
        "gh pr create", (0, "https://example.test/pull/16\n"))
    _main(reader, root, run, answers(True))
    assert reviewed == ["7-task-7"]


def test_a_kept_build_declined_gets_no_spec_review(reader, root, reviewed):
    wt = _built(root.parent)
    listed = f"worktree {wt}\nHEAD def\nbranch refs/heads/7-task-7\n"
    run = Run().on("gh api user", (0, "approver-a\n")).on(
        "git worktree list --porcelain", (0, listed)).on("git log", (0, BUILT))
    _main(reader, root, run, answers(False))
    assert reviewed == []


@pytest.mark.parametrize("push,expected", [(True, ["7-task-7"]), (False, [])])
def test_a_review_pushed_gets_its_spec_review(reader, root, reviewed, capsys, push, expected):
    run, _ = _review_session(reader, root, lambda wt: None)
    ask = answers(True, push)
    assert _main(reader, root, run, ask) == 0, capsys.readouterr().err
    assert ask.asked == [REVIEW_Q, PUSH_21]
    assert reviewed == expected


# --- finding 3: FREE keeps work that is only on this machine ------------------------------------


def test_free_refuses_a_local_branch_with_commits_not_pushed(reader, root):
    reader.branches = ["7-task-7"]
    run = Run().on("git branch --list", (0, "7-task-7\n")).on("git log", (0, BUILT))
    run.on("git rev-list --count origin/main..origin/7-task-7", (0, "1\n"))
    run.on("git rev-parse", (0, "tree-a\n"))
    with pytest.raises(next_task.Refused) as refused:
        next_task.free(REPO, 7, reader, run, root)
    text = str(refused.value)
    assert "7-task-7 has 2 commits not pushed" in text
    assert "run make next again" in text and "by hand" in text
    assert run.ran("gh") == [] and run.ran("git", "push") == []
    assert run.ran("git", "branch", "-D") == []


def test_free_counts_commits_beyond_origins_branch(reader, root):
    run = Run().on("git branch --list", (0, "7-task-7\n")).on(
        "git log", (0, "a1a1a1a\tStart #7\n")).on(
        "git rev-parse --verify --quiet refs/remotes/origin/7-task-7", (0, "abc\n")).on(
        "git rev-list --count origin/7-task-7..7-task-7", (0, "3\n"))
    with pytest.raises(next_task.Refused, match="7-task-7 has 3 commits not pushed"):
        next_task.free(REPO, 7, reader, run, root)
    assert run.ran("gh") == []


def test_free_refuses_the_kept_worktrees_branch(reader, root):
    wt = root.parent / "project-7"
    (wt / ".factory").mkdir(parents=True)
    run = Run().on("git branch --show-current", (0, "7-task-7\n")).on("git log", (0, BUILT))
    with pytest.raises(next_task.Refused, match="7-task-7 has 2 commits not pushed"):
        next_task.free(REPO, 7, reader, run, root)
    assert run.ran("gh") == []


def test_after_does_not_offer_free_while_work_is_not_pushed(reader, tmp_path):
    verdict = Verdict(ready=True, reason="ready", step="build", issue=7, step_id="P1-S7")
    run = Run().on("git log", (0, BUILT))
    text = next_task.after(verdict, tmp_path, run, reader, REPO, "approver-a", branch="7-task-7")
    assert "FREE" not in text
    assert "2 commits on 7-task-7 are not pushed: run make next again to push them" in text


# --- finding 4: the agent's login pushes and opens the pull request ------------------------------


def _agent_push(root, tmp_path, reader, ask=None):
    wt = _built(tmp_path)
    run = Run().on("git log", (0, BUILT)).on("gh pr create", (0, "https://example.test/pull/14\n"))
    line = next_task.push_and_open(run, reader, ask or answers(True), REPO, 7, wt, "7-task-7",
                                   "Task 7", environ={"PATH": "/bin", "GITHUB_TOKEN": "mine"},
                                   root=root)
    return run, line


def _no_token_anywhere(run, capsys):
    for args, _ in run.calls:
        assert not any(TOKEN in word for word in args)
    out = capsys.readouterr()
    assert TOKEN not in out.out and TOKEN not in out.err


def test_with_an_agent_login_the_push_and_the_pr_use_the_agents_token(reader, root, tmp_path,
                                                                      capsys):
    with_tool(root, "claude-code", agent="factory-bot")
    _token(tmp_path)
    run, line = _agent_push(root, tmp_path, reader)
    assert line == "pull request: https://example.test/pull/14"
    (_, push), = [c for c in run.calls if c[0][:2] == ["git", "-C"] and "push" in c[0]]
    (_, made), = [c for c in run.calls if c[0][:3] == ["gh", "pr", "create"]]
    for kw in (push, made):
        env = kw["env"]
        assert env["GH_TOKEN"] == TOKEN and "GITHUB_TOKEN" not in env
        assert env["GIT_CONFIG_COUNT"] == "2"
        assert env["GIT_CONFIG_VALUE_1"] == "!gh auth git-credential"
        assert env["GIT_CONFIG_VALUE_0"] == "" and env["PATH"] == "/bin"
    assert "the agent's login (factory-bot)" in capsys.readouterr().out
    _no_token_anywhere(run, capsys)


def test_without_an_agent_login_the_person_pushes(reader, root, tmp_path, capsys):
    _token(tmp_path)                                     # a token, but no AGENT_LOGIN
    run, _ = _agent_push(root, tmp_path, reader)
    (_, push), = [c for c in run.calls if c[0][:2] == ["git", "-C"] and "push" in c[0]]
    (_, made), = [c for c in run.calls if c[0][:3] == ["gh", "pr", "create"]]
    assert "GH_TOKEN" not in push["env"] and push["env"]["GITHUB_TOKEN"] == "mine"
    assert "GH_TOKEN" not in (made.get("env") or {})


def test_an_agent_login_with_no_token_here_uses_the_persons_sign_in(reader, root, tmp_path,
                                                                   capsys):
    with_tool(root, "claude-code", agent="factory-bot")
    run, line = _agent_push(root, tmp_path, reader)
    assert line == "pull request: https://example.test/pull/14"
    (_, push), = [c for c in run.calls if c[0][:2] == ["git", "-C"] and "push" in c[0]]
    assert "GH_TOKEN" not in push["env"]
    assert "this machine has no agent token" in capsys.readouterr().out


def test_an_agent_token_open_to_others_pushes_nothing(reader, root, tmp_path, capsys):
    with_tool(root, "claude-code", agent="factory-bot")
    os.chmod(_token(tmp_path), 0o644)
    ask = answers(True)
    run, line = _agent_push(root, tmp_path, reader, ask)
    assert line is None and ask.asked == []
    assert run.ran("git", "push") == [] and run.ran("gh", "pr") == []
    assert "can be read by others" in capsys.readouterr().out


def test_the_reply_and_the_description_go_out_as_the_agent(reader, root, tmp_path, capsys):
    with_tool(root, "claude-code", agent="factory-bot")
    _token(tmp_path)

    def writes(wt):
        (wt / ".factory" / "next" / "reply-7.md").write_text("Fixed.\n")
        (wt / ".factory" / "next" / "pr-7.md").write_text("Closes #7, renamed\n")
    run, _ = _review_session(reader, root, writes, commits="a1a1a1a\tStart #7\n")
    _posted(root, run)
    assert _main(reader, root, run, answers(True, True, True)) == 0, capsys.readouterr().err
    for words in (["gh", "pr", "view"], ["gh", "pr", "comment"], ["gh", "pr", "edit"]):
        (_, kw), = [c for c in run.calls if c[0][:3] == words]
        assert kw["env"]["GH_TOKEN"] == TOKEN
    _no_token_anywhere(run, capsys)


def test_with_an_agent_login_its_pull_requests_are_looked_for_too(reader, root):
    with_tool(root, "claude-code", agent="factory-bot")
    add_built(reader, make_issue(7))
    run = _review_run([_pr()])
    _main(reader, root, run, answers(False))
    authors = [words[words.index("--author") + 1] for words in run.ran("gh", "pr", "list")]
    assert authors == ["@me", "factory-bot"]


# --- security review of the integration fixes -----------------------------------------------


def test_bidi_and_zero_width_marks_are_shown():
    text = "a\u202eb\u2066c\u200bd\ufeffe\u200fz\u2069"
    assert next_task.visible(text) == \
        "a<U+202E>b<U+2066>c<U+200B>d<U+FEFF>e<U+200F>z<U+2069>"


def test_a_long_text_opens_the_pager_on_a_terminal(monkeypatch, capsys):
    paged = []
    monkeypatch.setattr(next_task, "_terminal", lambda: True)
    monkeypatch.setattr(next_task, "_page", lambda text: paged.append(text) or True)
    text = "".join(f"line {i}\n" for i in range(1, 62))
    next_task._show_text("reply to the reviewers", text, next_task._say)
    out = capsys.readouterr().out
    assert paged == [text] and "showing the whole text" in out and "line 1\n" not in out


def test_a_long_text_with_no_terminal_is_printed_whole(monkeypatch, capsys):
    monkeypatch.setattr(next_task, "_terminal", lambda: False)
    text = "".join(f"line {i}\n" for i in range(1, 62)) + "hidden\u202e end\n"
    next_task._show_text("reply to the reviewers", text, next_task._say)
    out = capsys.readouterr().out
    assert "showing the whole text" in out and "  | line 61" in out
    assert "  | hidden<U+202E> end" in out


def test_the_pager_gets_the_text_with_marks_shown(monkeypatch):
    seen = []

    def fake(words, **kw):
        seen.append((words, kw["input"]))
        return next_task.subprocess.CompletedProcess(words, 0)
    monkeypatch.setattr(next_task.subprocess, "run", fake)
    monkeypatch.setenv("PAGER", "more -s")
    assert next_task._page("a\x1b[2Jb\n")
    assert seen == [(["more", "-s"], "a^[[2Jb\n")]


@pytest.mark.parametrize("kind", ["link", "open"])
def test_a_token_swapped_after_the_check_is_not_read(tmp_path, kind):
    home = tmp_path / "home"
    path = agent_identity.save_token(home, TOKEN)
    if kind == "link":
        other = tmp_path / "other"
        other.write_text(TOKEN)
        os.chmod(other, 0o600)
        path.unlink()
        path.symlink_to(other)
        with pytest.raises(OSError):
            agent_identity.read_token(home)
    else:
        os.chmod(path, 0o644)
        with pytest.raises(ValueError):
            agent_identity.read_token(home)


def test_the_agents_push_never_asks_on_the_terminal():
    env = agent_identity.agent_env(TOKEN, {})
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_a_pull_request_not_built_on_this_machine_is_not_offered(reader, root):
    add_built(reader, make_issue(7))
    run = _review_run([_pr()]).on(
        "git rev-parse --verify --quiet refs/heads/7-task-7", (1, ""))
    ask = answers(False)
    _main(reader, root, run, ask)
    assert not any("review comments" in q for q in ask.asked)
    assert run.ran("gh", "api", "repos/owner-a/project/pulls/21/reviews") == []


@pytest.mark.parametrize("here", ["session", "worktree", "branch"])
def test_a_pull_request_built_here_is_offered(reader, root, here):
    add_built(reader, make_issue(7))
    run = _review_run([_pr()], record=SID if here == "session" else None, root=root)
    if here != "branch":
        run.on("git rev-parse --verify --quiet refs/heads/7-task-7", (1, ""))
    if here == "worktree":
        _built(root.parent)
    ask = answers(False)
    _main(reader, root, run, ask)
    assert ask.asked[0] == REVIEW_Q
