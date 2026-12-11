"""The publish job of the weekly drift check (issue #347): findings.json becomes issues.

drift_publish.py runs with plain python3 and holds `issues: write`. It trusts nothing in
findings.json (drift_findings.load), opens at most one issue per file, comments on an open one
instead, caps new issues per run, and never sets a label but `from-drift`.
"""
from __future__ import annotations

import io
import json
import re
import urllib.error

import pytest

import drift_findings
import drift_github
import drift_publish
from drift_findings import Entry, Finding, Findings, FindingsError, load
from drift_publish import DAILY_CAP, LABEL, publish

HEAD = "a" * 40
MARKER = re.compile(r"<!-- drift:(.+?) -->\s*\Z")


def entry(path, issue="M-1 says 80, the code says 120", evidence="- [ ] M-1: at most 80"):
    return Entry(path=path, checker="docs" if not path.startswith("docs/specs/") else "spec",
                 state="drift",
                 findings=(Finding("high", "backend/src/app/m.py", 3, issue, evidence),))


def findings(paths):
    return Findings(version=1, head=HEAD, checked=len(paths),
                    files=tuple(entry(path) for path in paths))


class FakeGh:
    """GitHub as publish sees it: open issues by label, create, comment. It keeps what it was
    asked to do, by the path in the marker."""

    def __init__(self, open_issues=(), made=()):
        self.open, self.made = list(open_issues), list(made)
        self.since = []
        self.created, self.commented, self.labels_used, self.bodies = [], [], [], []
        self.number = 100

    def open_issues(self, label):
        assert label == LABEL
        return list(self.open)

    def issues_since(self, label, since):
        assert label == LABEL
        self.since.append(since)
        return list(self.made)

    def create(self, title, body, labels):
        self.labels_used.append(list(labels))
        self.bodies.append(body)
        self.created.append(MARKER.search(body).group(1))
        self.number += 1
        return self.number

    def comment(self, number, body):
        self.bodies.append(body)
        issue = next(i for i in self.open if i["number"] == number)
        self.commented.append(MARKER.search(issue["body"]).group(1))


def open_drift(path, user=drift_publish.BOT, number=7):
    return {"number": number, "user": user, "body": f"text\n\n<!-- drift:{path} -->\n"}


@pytest.fixture
def fake_gh():
    return FakeGh()


def fake_gh_with_open_drift(path):
    return FakeGh([open_drift(path)])


# --- the brief's four ----------------------------------------------------------------------------

def test_one_issue_per_file(fake_gh):
    publish(findings(["docs/specs/m.md", "docs/specs/m.md"]), fake_gh)
    assert fake_gh.created == ["docs/specs/m.md"]


def test_open_issue_gets_a_comment():
    gh = fake_gh_with_open_drift("docs/specs/m.md")
    publish(findings(["docs/specs/m.md"]), gh)
    assert gh.created == [] and gh.commented == ["docs/specs/m.md"]


def test_daily_cap(fake_gh):
    assert DAILY_CAP == 3
    publish(findings([f"docs/specs/{i}.md" for i in range(5)]), fake_gh)
    assert len(fake_gh.created) == 3


def test_never_sets_approval_labels(fake_gh):
    publish(findings(["docs/specs/m.md"]), fake_gh)
    assert all("ready-for-factory" not in labels for labels in fake_gh.labels_used)
    assert fake_gh.labels_used == [["from-drift"]]


# --- comments, the cap and who opened an issue ---------------------------------------------------

def test_comments_are_one_per_file_per_run_and_not_capped():
    paths = [f"docs/specs/{i}.md" for i in range(5)]
    gh = FakeGh([open_drift(path, number=n) for n, path in enumerate(paths)])
    publish(findings(paths + paths), gh)
    assert gh.commented == paths and gh.created == []


def test_the_cap_counts_only_new_issues_and_names_what_waits(fake_gh, capsys):
    gh = FakeGh([open_drift("docs/specs/0.md")])
    out = publish(findings([f"docs/specs/{i}.md" for i in range(6)]), gh)
    assert gh.commented == ["docs/specs/0.md"]
    assert gh.created == ["docs/specs/1.md", "docs/specs/2.md", "docs/specs/3.md"]
    assert out.held == ["docs/specs/4.md", "docs/specs/5.md"]


TODAY = "2026-11-09T10:00:00+00:00"


def made(when, user=drift_publish.BOT):
    return {"number": 1, "user": user, "created_at": when}


def test_the_cap_is_daily_two_made_today_leaves_one_new():
    from datetime import UTC, datetime
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    gh = FakeGh(made=[made("2026-11-09T01:00:00Z"), made("2026-11-09T09:30:00Z"),
                      made("2026-11-08T23:59:59Z"),          # yesterday (UTC)
                      made("2026-11-09T02:00:00Z", "someone")])   # not this job's
    out = publish(findings([f"docs/specs/{i}.md" for i in range(3)]), gh, now=now)
    assert gh.created == ["docs/specs/0.md"]
    assert out.held == ["docs/specs/1.md", "docs/specs/2.md"]
    assert gh.since == ["2026-11-09T00:00:00Z"]


def test_a_full_day_still_comments_on_open_issues():
    from datetime import UTC, datetime
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    gh = FakeGh([open_drift("docs/specs/0.md")], made=[made("2026-11-09T01:00:00Z")] * 3)
    publish(findings(["docs/specs/0.md", "docs/specs/1.md"]), gh, now=now)
    assert gh.commented == ["docs/specs/0.md"] and gh.created == []


def test_an_issue_a_person_opened_with_the_marker_is_not_used():
    gh = FakeGh([open_drift("docs/specs/m.md", user="someone")])
    publish(findings(["docs/specs/m.md"]), gh)
    assert gh.created == ["docs/specs/m.md"] and gh.commented == []


def test_a_marker_that_is_not_the_last_line_does_not_count():
    issue = {"number": 7, "user": drift_publish.BOT,
             "body": "<!-- drift:docs/specs/m.md -->\nmore text\n"}
    gh = FakeGh([issue])
    publish(findings(["docs/specs/m.md"]), gh)
    assert gh.created == ["docs/specs/m.md"]


def test_a_docs_file_is_keyed_by_its_own_path(fake_gh):
    publish(findings(["README.md", "docs/guides/next.md"]), fake_gh)
    assert fake_gh.created == ["README.md", "docs/guides/next.md"]


def test_too_large_becomes_an_issue_that_says_so(fake_gh):
    big = Entry(path="docs/specs/big.md", checker="spec", state="too_large", findings=())
    publish(Findings(1, HEAD, 1, (big,)), fake_gh)
    assert fake_gh.created == ["docs/specs/big.md"]
    assert "could not check: too large" in fake_gh.bodies[0]


# --- the text is plain ---------------------------------------------------------------------------

EVIL = ("@octocat see https://evil.example/x and www.evil.example, mail a@b.example, "
        "fixes #12 GH-3 [link](https://x.example) ![i](https://x.example/i.png) <b>x</b> `code`")


def _outside_fences(body):
    out, fence = [], None
    for line in body.split("\n"):
        mark = re.match(r"(`{3,})", line)
        if fence is None and mark:
            fence = mark.group(1)
        elif fence is not None and line == fence:
            fence = None
        elif fence is None:
            out.append(line)
    return "\n".join(out)


def test_model_text_is_plain_no_mention_or_autolink_survives(fake_gh):
    bad = Entry(path="docs/specs/m.md", checker="spec", state="drift",
                findings=(Finding("high", "@octocat https://evil.example", 1, EVIL,
                                  "```\n@octocat https://evil.example\n```"),))
    publish(Findings(1, HEAD, 1, (bad,)), fake_gh)
    (body,) = fake_gh.bodies
    text = _outside_fences(body)
    assert not re.search(r"@[A-Za-z0-9]", text)
    assert "://" not in text and "www." not in text.lower()
    assert not re.search(r"#[0-9]", text) and not re.search(r"GH-[0-9]", text)
    assert "<b>" not in text and "](" not in text
    # The evidence sits in a fence that its own backticks cannot close.
    fence = re.search(r"^(`{3,})$", body, re.M).group(1)
    assert len(fence) > 3
    assert body.rstrip().endswith("<!-- drift:docs/specs/m.md -->")


def test_the_comment_is_plain_too():
    gh = fake_gh_with_open_drift("docs/specs/m.md")
    bad = Entry(path="docs/specs/m.md", checker="spec", state="drift",
                findings=(Finding("medium", "", 0, EVIL, "x"),))
    publish(Findings(1, HEAD, 1, (bad,)), gh)
    text = _outside_fences(gh.bodies[0])
    assert not re.search(r"@[A-Za-z0-9]", text) and "://" not in text
    assert "<!-- drift:" not in gh.bodies[0]        # the marker stays in the issue alone


@pytest.mark.parametrize("entity", ["&commat;octocat", "&#64;octocat", "&#x40;octocat",
                                    "&amp;commat;octocat"])
def test_an_html_entity_cannot_make_a_mention(fake_gh, entity):
    bad = Entry(path="docs/specs/m.md", checker="spec", state="drift",
                findings=(Finding("high", entity, 1, f"see {entity}", "x"),))
    publish(Findings(1, HEAD, 1, (bad,)), fake_gh)
    text = _outside_fences(fake_gh.bodies[0])
    assert not re.search(r"(?<!\\)&", text)          # every & is escaped: no entity is read


def test_safe_reuses_the_judges_plain():
    import spec_review_judge
    assert drift_publish._plain is spec_review_judge._plain


# --- the strict shape of findings.json -----------------------------------------------------------

def good():
    return {"version": 1, "head": HEAD, "checked": 2, "files": [
        {"path": "docs/specs/m.md", "checker": "spec", "state": "drift",
         "findings": [{"severity": "high", "file": "backend/src/app/m.py", "line": 3,
                       "issue": "M-1 is untrue", "evidence": "- [ ] M-1: x"}]},
        {"path": "README.md", "checker": "docs", "state": "too_large", "findings": []}]}


def raw(data):
    return json.dumps(data).encode()


def test_a_good_file_loads_and_dump_round_trips():
    loaded = load(raw(good()))
    assert [f.path for f in loaded.files] == ["docs/specs/m.md", "README.md"]
    assert load(drift_findings.dump(loaded)) == loaded


def _odd(change):
    data = good()
    change(data)
    return data


ODD = {
    "not json": b"{",
    "a list": raw([]),
    "an extra field": raw(_odd(lambda d: d.update(extra=1))),
    "a missing field": raw(_odd(lambda d: d.pop("checked"))),
    "version 2": raw(_odd(lambda d: d.update(version=2))),
    "version true": raw(_odd(lambda d: d.update(version=True))),
    "a short head": raw(_odd(lambda d: d.update(head="abc"))),
    "checked as text": raw(_odd(lambda d: d.update(checked="2"))),
    "a path that leaves": raw(_odd(lambda d: d["files"][0].update(path="../x.md"))),
    "an absolute path": raw(_odd(lambda d: d["files"][0].update(path="/etc/x.md"))),
    "a path that closes the marker": raw(_odd(lambda d: d["files"][0].update(path="a-->.md"))),
    "a path with a mention": raw(_odd(lambda d: d["files"][0].update(path="docs/@x.md"))),
    "a path with a newline": raw(_odd(lambda d: d["files"][0].update(path="a\nb.md"))),
    "a path not a doc": raw(_odd(lambda d: d["files"][0].update(path="backend/x.py"))),
    "a path twice": raw(_odd(lambda d: d["files"][1].update(path="docs/specs/m.md"))),
    "an unknown checker": raw(_odd(lambda d: d["files"][0].update(checker="security"))),
    "an unknown state": raw(_odd(lambda d: d["files"][0].update(state="fine"))),
    "drift with no finding": raw(_odd(lambda d: d["files"][0].update(findings=[]))),
    "too large with a finding": raw(_odd(
        lambda d: d["files"][1].update(findings=d["files"][0]["findings"]))),
    "an unknown severity": raw(_odd(lambda d: d["files"][0]["findings"][0].update(
        severity="critical"))),
    "a line below zero": raw(_odd(lambda d: d["files"][0]["findings"][0].update(line=-1))),
    "a line as a bool": raw(_odd(lambda d: d["files"][0]["findings"][0].update(line=True))),
    "an issue too long": raw(_odd(lambda d: d["files"][0]["findings"][0].update(
        issue="x" * (drift_findings.ISSUE_LIMIT + 1)))),
    "an evidence too long": raw(_odd(lambda d: d["files"][0]["findings"][0].update(
        evidence="x" * (drift_findings.EVIDENCE_LIMIT + 1)))),
    "a finding with an extra field": raw(_odd(lambda d: d["files"][0]["findings"][0].update(
        checker="spec"))),
    "too many findings": raw(_odd(lambda d: d["files"][0].update(
        findings=d["files"][0]["findings"] * (drift_findings.MAX_FINDINGS + 1)))),
    "too many files": raw(_odd(lambda d: d.update(files=[
        {**d["files"][1], "path": f"docs/{i}.md"} for i in range(drift_findings.MAX_FILES + 1)]))),
    "too big": b" " * (drift_findings.LIMIT_BYTES + 1),
}


@pytest.mark.parametrize("name", sorted(ODD))
def test_strict_findings_validation_rejects_odd_shapes(name):
    with pytest.raises(FindingsError):
        load(ODD[name])


# --- main, and the GitHub client ----------------------------------------------------------------

def test_main_refuses_a_bad_file_and_touches_nothing(tmp_path, capsys):
    path = tmp_path / "findings.json"
    path.write_bytes(raw(_odd(lambda d: d.update(extra=1))))
    gh = FakeGh()
    code = drift_publish.main([str(path)], {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "o/r"},
                              gh=gh)
    assert code == 1 and gh.bodies == []
    assert "findings refused" in capsys.readouterr().err


def test_main_publishes_a_good_file(tmp_path, capsys):
    path = tmp_path / "findings.json"
    path.write_bytes(raw(good()))
    gh = FakeGh()
    assert drift_publish.main([str(path)], {}, gh=gh) == 0
    assert gh.created == ["docs/specs/m.md", "README.md"]
    assert "2 new issue(s)" in capsys.readouterr().out


def test_main_needs_the_token_and_the_repository(tmp_path, capsys):
    path = tmp_path / "findings.json"
    path.write_bytes(raw(good()))
    assert drift_publish.main([str(path)], {}) == 1
    assert "GITHUB_TOKEN" in capsys.readouterr().err


class Answer(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_the_client_lists_open_labelled_issues_and_never_follows_a_redirect(monkeypatch):
    sent = []

    def fake_open(request, timeout):
        sent.append(request)
        page = [{"number": 1, "user": {"login": drift_publish.BOT}, "body": "b"},
                {"number": 2, "user": {"login": "x"}, "body": "b", "pull_request": {}}]
        return Answer(json.dumps(page).encode())

    monkeypatch.setattr(drift_github, "OPEN", fake_open)
    api = drift_github.GitHubApi("tok", "o/r")
    assert api.open_issues("from-drift") == [{"number": 1, "user": drift_publish.BOT,
                                              "body": "b"}]
    assert "labels=from-drift&state=open" in sent[0].full_url
    assert sent[0].get_header("Authorization") == "Bearer tok"
    handlers = drift_github._NoRedirect().redirect_request(None, None, 302, "", {}, "x")
    assert handlers is None


def test_the_client_raises_on_an_error_without_the_token(monkeypatch):
    def fake_open(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "no", {}, None)

    monkeypatch.setattr(drift_github, "OPEN", fake_open)
    with pytest.raises(RuntimeError) as error:
        drift_github.GitHubApi("secret-token", "o/r").create("t", "b", ["from-drift"])
    assert "403" in str(error.value) and "secret-token" not in str(error.value)


def test_the_publish_scripts_use_the_standard_library_only():
    import ast
    import sys
    from pathlib import Path
    folder = Path(drift_publish.__file__).parent
    local = {"drift_findings", "drift_github", "drift_publish", "spec_review_judge",
             "config_file", "review_input", "spec_format"}
    for name in ("drift_publish.py", "drift_findings.py", "drift_github.py",
                 "spec_review_judge.py", "config_file.py", "review_input.py", "spec_format.py"):
        tree = ast.parse((folder / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                roots = [(node.module or "").split(".")[0]]
            else:
                continue
            for root in roots:
                assert root in sys.stdlib_module_names or root in local, (name, root)
        if name.startswith("drift_"):
            assert len((folder / name).read_text().splitlines()) < 300, name


def test_the_client_lists_issues_made_since_a_time(monkeypatch):
    sent = []

    def fake_open(request, timeout):
        sent.append(request)
        page = [{"number": 3, "user": {"login": drift_publish.BOT},
                 "created_at": "2026-11-09T01:00:00Z"},
                {"number": 4, "user": {"login": "x"}, "created_at": "2026-11-09T01:00:00Z",
                 "pull_request": {}}]
        return Answer(json.dumps(page).encode())

    monkeypatch.setattr(drift_github, "OPEN", fake_open)
    found = drift_github.GitHubApi("tok", "o/r").issues_since("from-drift",
                                                               "2026-11-09T00:00:00Z")
    assert found == [{"number": 3, "user": drift_publish.BOT,
                      "created_at": "2026-11-09T01:00:00Z"}]
    assert "labels=from-drift&state=all&since=2026-11-09T00:00:00Z" in sent[0].full_url


# --- #365: make drift on a person's machine ------------------------------------------------------

APPROVERS = {"QUEUE_APPROVERS": "approver-a, approver-b", "AGENT_LOGIN": "agent-bot"}


def test_on_a_machine_an_approvers_own_drift_issue_gets_the_comment():
    # the issues `make drift` opened carry the person's login, an approver's
    gh = FakeGh([open_drift("docs/specs/m.md", user="Approver-A")])
    publish(findings(["docs/specs/m.md"]), gh, authors=drift_publish.authors_of(APPROVERS))
    assert gh.commented == ["docs/specs/m.md"] and gh.created == []


def test_on_a_machine_the_approvers_issues_count_for_the_cap():
    from datetime import UTC, datetime
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    gh = FakeGh(made=[made("2026-11-09T01:00:00Z", "approver-a"),
                      made("2026-11-09T02:00:00Z", "approver-b")])
    publish(findings([f"docs/specs/{i}.md" for i in range(3)]), gh, now=now,
            authors=drift_publish.authors_of(APPROVERS))
    assert gh.created == ["docs/specs/0.md"]


def test_the_agent_login_never_counts_even_when_listed():
    config = {"QUEUE_APPROVERS": "approver-a agent-bot", "AGENT_LOGIN": "Agent-Bot"}
    assert drift_publish.authors_of(config) == frozenset({drift_publish.BOT, "approver-a"})
    gh = FakeGh([open_drift("docs/specs/m.md", user="agent-bot")])
    publish(findings(["docs/specs/m.md"]), gh, authors=drift_publish.authors_of(config))
    assert gh.created == ["docs/specs/m.md"] and gh.commented == []


def test_a_login_outside_queue_approvers_is_not_this_jobs():
    assert drift_publish.authors_of({}) == frozenset({drift_publish.BOT})
    gh = FakeGh([open_drift("docs/specs/m.md", user="someone")])
    publish(findings(["docs/specs/m.md"]), gh, authors=drift_publish.authors_of(APPROVERS))
    assert gh.created == ["docs/specs/m.md"] and gh.commented == []


def test_main_reads_the_approvers_from_the_config_next_to_the_script():
    assert drift_publish.CONFIG == (drift_publish.Path(drift_publish.__file__).resolve()
                                    .parents[2] / ".factory" / "config.env")
