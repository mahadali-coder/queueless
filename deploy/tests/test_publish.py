"""The watch's `publish` job (deploy/watch/publish.py). A fake GitHub stands in for the real one.
"""
from __future__ import annotations

import importlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fd = importlib.import_module("deploy.watch.findings")
gb = importlib.import_module("deploy.watch.github")
pb = importlib.import_module("deploy.watch.publish")

BOT = "github-actions[bot]"
TODAY = date(2026, 10, 19)
RUN_AT = "2026-10-19T09:00:00Z"
OWNER = "owner-a"
# A handle, built so that this file holds none.
HANDLE = "@" + "someone"


def check(key="health:production", state="firing", kind="health", fields=()):
    return fd.Finding(key, kind, fd.LABEL_OF[kind], state, f"Check {key}", list(fields))


def findings_of(checks=(), run_at=RUN_AT):
    return fd.Findings(1, run_at, None, 0, list(checks), None, None, None, [])


class FakeGitHub:
    def __init__(self, issues=None, labels=("from-monitor", "from-production"), refuse=()):
        self.store: list[dict] = list(issues or [])
        self.writes: list[tuple] = []
        self.day = TODAY
        self.labels = set(labels)
        self.refuse = set(refuse)          # titles whose create GitHub refuses

    def label_exists(self, name):
        return name in self.labels

    def issues(self, label):
        return [dict(issue) for issue in self.store if label in issue["labels"]]

    def create(self, title, body, labels, assignees=None):
        if title in self.refuse:
            raise RuntimeError("GitHub answered 422 to POST /repos/x/issues")
        number = 100 + len(self.store)
        self.store.append({"number": number, "title": title, "body": body, "labels": labels,
                           "assignees": assignees, "state": "open", "closed_at": None,
                           "user": BOT, "created_at": f"{self.day.isoformat()}T09:00:00Z"})
        self.writes.append(("create", number))
        return number

    def edit(self, number, body):
        self.by(number)["body"] = body
        self.writes.append(("edit", number))

    def comment(self, number, body):
        self.writes.append(("comment", number, body))

    def by(self, number):
        return next(issue for issue in self.store if issue["number"] == number)

    def comments(self):
        return [write for write in self.writes if write[0] == "comment"]


def sync(gh, checks, today=TODAY, run_at=RUN_AT):
    gh.day = today
    return pb.publish(findings_of(checks, run_at), gh, OWNER, today)


def actions(lines):
    return [line.split()[0] for line in lines]


def many(n):
    return [check(f"disk:k{i}", kind="disk") for i in range(n)]


def test_second_run_creates_nothing():
    gh = FakeGitHub()
    checks = [check(), check("backup:old", kind="backup")]
    assert actions(sync(gh, checks)) == ["created", "created"]
    assert actions(sync(gh, checks)) == ["unchanged", "unchanged"]
    assert len(gh.store) == 2
    for issue in gh.store:
        assert issue["labels"] == ["from-monitor"]
        lines = issue["body"].strip().splitlines()
        assert lines[0] == gb.WARNING
        assert lines[-1].startswith("<!-- feedback-key: ")


def test_one_issue_per_key():
    gh = FakeGitHub()
    checks = [check("health:production"), check("deploy:not-live", kind="deploy")]
    assert actions(sync(gh, checks)) == ["created"] * 2
    for _ in range(2):
        assert actions(sync(gh, checks)) == ["unchanged"] * 2
    keys = [gb.MARKER.search(issue["body"]).group(1) for issue in gh.store]
    assert sorted(keys) == ["deploy:not-live", "health:production"]


def test_only_bot_issues_count():
    person = {"number": 5, "title": "mine", "labels": ["from-monitor"],
              "body": "copied\n<!-- feedback-key: health:production -->", "state": "open",
              "closed_at": None, "user": "a-person", "created_at": "2026-10-19T01:00:00Z"}
    gh = FakeGitHub([person])
    assert actions(sync(gh, [check()])) == ["created"]
    assert person["body"].startswith("copied")


def test_a_field_change_edits_the_body_without_a_comment():
    gh = FakeGitHub()
    sync(gh, [check("observe:slow-request", kind="alert", fields=[("count", 1)])])
    for count in range(2, 6):
        lines = sync(gh, [check("observe:slow-request", kind="alert", fields=[("count", count)])])
        assert actions(lines) == ["updated"]
    assert gh.comments() == []
    assert [w[0] for w in gh.writes] == ["create"] + ["edit"] * 4
    assert "- count: 5" in gh.store[0]["body"]


def test_alert_count_growth_edits_without_notify():
    """The same alert fires again and again: one issue, body edits, no comment."""
    gh = FakeGitHub()
    for count in range(1, 30):
        sync(gh, [check("observe:model-errors", kind="alert", fields=[("count", count)])])
    assert len(gh.store) == 1 and gh.comments() == []


def test_alert_issue_carries_no_row_values():
    item = check("observe:slow-request", kind="alert",
                 fields=[("alert", "slow-request"), ("count", 3),
                         ("first fired (UTC)", "2026-10-19T08:00:00Z"),
                         ("last fired (UTC)", "2026-10-19T08:30:00Z")])
    body = pb.body_of(item)
    assert body.splitlines() == [
        gb.WARNING, "", "- alert: `slow-request`", "- count: 3",
        "- first fired (UTC): `2026-10-19T08:00:00Z`", "- last fired (UTC): `2026-10-19T08:30:00Z`",
        "", pb.LOOK, "", "<!-- feedback-key: observe:slow-request -->"]
    assert pb.LOOK not in pb.body_of(check())


def test_closed_issue_seen_again_gets_one_comment_and_stays_closed():
    gh = FakeGitHub()
    sync(gh, [check()])
    issue = gh.store[0]
    issue.update(state="closed", closed_at="2026-10-19T08:30:00Z")
    assert actions(sync(gh, [check()])) == ["commented"]
    assert len(gh.comments()) == 1 and issue["state"] == "closed"
    assert actions(sync(gh, [check()], run_at="2026-10-19T09:15:00Z")) == ["unchanged"]
    # Another day, still the same closing: no new comment.
    assert actions(sync(gh, [check()], TODAY + timedelta(days=1),
                        "2026-10-20T09:00:00Z")) == ["unchanged"]
    assert len(gh.comments()) == 1
    assert issue["body"].splitlines()[-1] == "<!-- feedback-key: health:production -->"


def test_closed_again_after_reopening_gets_a_new_comment_on_another_day():
    gh = FakeGitHub()
    sync(gh, [check()])
    issue = gh.store[0]
    issue.update(state="closed", closed_at="2026-10-19T08:30:00Z")
    sync(gh, [check()])
    issue.update(closed_at="2026-10-19T09:10:00Z")
    assert actions(sync(gh, [check()], run_at="2026-10-19T09:30:00Z")) == ["unchanged"]
    assert actions(sync(gh, [check()], TODAY + timedelta(days=1),
                        "2026-10-20T09:00:00Z")) == ["commented"]
    assert len(gh.comments()) == 2


def test_closed_issue_not_seen_after_closing_gets_no_comment():
    gh = FakeGitHub()
    sync(gh, [check()])
    gh.store[0].update(state="closed", closed_at="2026-10-19T10:00:00Z")
    assert actions(sync(gh, [check()])) == ["unchanged"]
    assert not gh.comments()


def test_a_body_github_stored_without_the_last_newline_is_unchanged():
    gh = FakeGitHub()
    sync(gh, [check()])
    gh.store[0]["body"] = gh.store[0]["body"].rstrip("\n").replace("\n", "\r\n")
    assert actions(sync(gh, [check()])) == ["unchanged"]


def test_ten_new_a_day_then_overflow():
    gh = FakeGitHub()
    twelve = many(12)
    lines = sync(gh, twelve)
    assert actions(lines).count("created") == 11            # ten issues and the overflow one
    assert [line for line in lines if line.startswith("overflow ")] == [
        "overflow disk:k10", "overflow disk:k11"]
    assert lines[-1] == "created overflow:2026-10-19 (2 listed)"
    over = gh.store[-1]
    assert over["title"] == "Overflow: more than 10 new issues on 2026-10-19"
    assert over["labels"] == ["from-monitor"] and over["assignees"] == [OWNER]
    assert "- `Check disk:k10`" in over["body"] and "- `Check disk:k11`" in over["body"]
    assert over["body"].startswith(gb.WARNING)
    # The same run again: nothing new, the overflow issue unchanged.
    assert sync(gh, twelve)[-1] == "unchanged overflow:2026-10-19 (2 listed)"
    # One more key later that day: listed in the same issue, edited, the old ones kept.
    assert sync(gh, many(13))[-1] == "updated overflow:2026-10-19 (3 listed)"
    assert len(gh.store) == 11
    assert all(f"disk:k{n}`" in over["body"] for n in (10, 11, 12))
    # The next day they get their own issues.
    assert actions(sync(gh, many(13), TODAY + timedelta(days=1))).count("created") == 3
    # Earlier issues of today count; yesterday's do not.
    earlier = FakeGitHub([{"number": n, "title": "t", "labels": ["from-monitor"],
                           "body": f"x\n<!-- feedback-key: disk:old{n} -->", "state": "open",
                           "closed_at": None, "user": BOT,
                           "created_at": f"{TODAY.isoformat()}T01:00:00Z"} for n in range(3)]
                         + [{"number": 9, "title": "t", "labels": ["from-monitor"],
                             "body": "x\n<!-- feedback-key: disk:old9 -->", "state": "open",
                             "closed_at": None, "user": BOT,
                             "created_at": "2026-10-18T23:00:00Z"}])
    assert actions(sync(earlier, twelve)).count("overflow") == 5


def test_comment_at_most_once_per_issue_a_day():
    gh = FakeGitHub()
    sync(gh, [check()])
    issue = gh.store[0]
    issue.update(state="closed", closed_at="2026-10-19T08:00:00Z")
    assert actions(sync(gh, [check()])) == ["commented"]      # seen again
    issue.update(state="open", closed_at=None)
    assert actions(sync(gh, [check(state="fine")])) == ["noted-fine"]
    assert len(gh.comments()) == 1
    assert "watch-fine-at" in issue["body"]
    # The next UTC day it may comment again.
    later = TODAY + timedelta(days=1)
    assert actions(sync(gh, [check()], later)) == ["updated"]
    assert actions(sync(gh, [check(state="fine")], later)) == ["fine-again"]
    assert len(gh.comments()) == 2


def test_fine_again_comment_once():
    gh = FakeGitHub()
    sync(gh, [check("backup:old", kind="backup")])
    lines = [sync(gh, [check("backup:old", "fine", "backup")])[0] for _ in range(3)]
    assert lines == ["fine-again backup:old", "fine backup:old", "fine backup:old"]
    (comment,) = gh.comments()
    assert comment[2] == f"Fine again at {RUN_AT} UTC. The issue stays open; a person closes it."
    assert gh.store[0]["state"] == "open"
    # Firing again removes the note without a comment; fine on another day comments again.
    assert actions(sync(gh, [check("backup:old", kind="backup")])) == ["updated"]
    assert "watch-fine-at" not in gh.store[0]["body"]
    later = TODAY + timedelta(days=1)
    assert actions(sync(gh, [check("backup:old", "fine", "backup")], later)) == ["fine-again"]
    assert len(gh.comments()) == 2
    # Fine with no issue, or a closed one: nothing.
    gh = FakeGitHub()
    assert sync(gh, [check(state="fine")]) == ["fine health:production"]
    sync(gh, [check()])
    gh.store[0].update(state="closed", closed_at="2026-10-19T10:00:00Z")
    assert sync(gh, [check(state="fine")]) == ["fine health:production"]
    assert gh.writes == [("create", 100)]


def test_not_run_changes_nothing():
    gh = FakeGitHub()
    sync(gh, [check()])
    before = json.dumps(gh.store)
    for _ in range(2):
        assert sync(gh, [check(state="not-run"), check("disk:low", "not-run", "disk")]) == [
            "not-run health:production", "not-run disk:low"]
    assert json.dumps(gh.store) == before
    assert gh.writes == [("create", 100)]


@pytest.mark.parametrize("kind,key", [
    ("health", "health:production"),
    ("deploy", "deploy:not-live"),
    ("backup", "backup:old"),
    ("backup", "backup:offsite-old"),
    ("observe", "observe:down"),
    ("disk", "disk:low"),
    ("alert", "observe:slow-request"),
])
def test_assigned_to_alert_owner_and_labelled(kind, key):
    gh = FakeGitHub()
    sync(gh, [check(key, kind=kind)])
    (made,) = gh.store
    assert made["labels"] == ["from-monitor"] and made["assignees"] == [OWNER]


def test_alert_owner_leading_at_is_stripped():
    assert pb.owner_login("@" + "name") == "name"
    assert pb.owner_login(" name \n") == "name"
    for bad in ("", "@", "@<owner>", "<owner>", "two words", "@" + "a@b", "-x", "x" * 40,
                "name\nother"):
        assert pb.owner_login(bad) == ""
    gh = FakeGitHub()
    pb.publish(findings_of([check()]), gh, "@" + "name", TODAY)
    assert gh.store[0]["assignees"] == ["name"]


ENV = {"GITHUB_TOKEN": "job-token", "GITHUB_REPOSITORY": "owner-a/app", "ALERT_OWNER": OWNER}


def write(tmp_path, f):
    path = tmp_path / "findings.json"
    path.write_bytes(fd.dump(f))
    return str(path)


@pytest.mark.parametrize("owner", ["", "@<owner>"])
def test_placeholder_alert_owner_fails_red(tmp_path, capsys, owner):
    gh = FakeGitHub()
    path = write(tmp_path, findings_of([check()]))
    code = pb.main([path], {**ENV, "ALERT_OWNER": owner}, github_api=lambda e: gh,
                   today=lambda: TODAY)
    assert code == 1
    assert len(gh.store) == 1 and gh.store[0]["assignees"] == []
    assert "ALERT_OWNER is empty" in capsys.readouterr().err


def test_a_normal_run_prints_the_actions_and_a_count(tmp_path, capsys):
    gh = FakeGitHub()
    path = write(tmp_path, findings_of([check(), check("disk:low", "fine", "disk")]))
    assert pb.main([path], ENV, github_api=lambda e: gh, today=lambda: TODAY) == 0
    out = capsys.readouterr().out
    assert "created health:production" in out
    assert "1 created, 0 updated" in out and "1 fine," in out
    assert "job-token" not in out


def test_bad_findings_fail_red_and_publish_nothing(tmp_path, capsys):
    gh = FakeGitHub()
    good = json.loads(fd.dump(findings_of([check()])))
    bad_files = {"extra.json": json.dumps({**good, "extra": 1}).encode(),
                 "big.json": json.dumps(good).encode() + b" " * (256 * 1024),
                 "text.json": b"not json"}
    for name, raw in bad_files.items():
        (tmp_path / name).write_bytes(raw)
        assert pb.main([str(tmp_path / name)], ENV, github_api=lambda e: gh,
                       today=lambda: TODAY) == 1
        assert "nothing written to GitHub" in capsys.readouterr().err
    assert pb.main([str(tmp_path / "missing.json")], ENV, github_api=lambda e: gh) == 1
    assert gh.writes == [] and gh.store == []


def test_hostile_values_stay_inert():
    item = check(fields=[("count", f"{HANDLE} #1"), ("label", "<b>x</b> `y`")])
    body = pb.body_of(item)
    assert f"- count: `{HANDLE} #1`" in body
    assert "- label: `<b>x</b> 'y'`" in body


def test_a_missing_label_fails_red_and_writes_nothing(tmp_path, capsys):
    gh = FakeGitHub(labels=set())
    path = write(tmp_path, findings_of([check()]))
    assert pb.main([path], ENV, github_api=lambda e: gh, today=lambda: TODAY) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "from-production, from-monitor does not exist" in err[0]
    assert "make labels" in err[0]
    assert gh.writes == [] and gh.store == []
    assert pb.missing_labels(FakeGitHub()) == []


def test_unreadable_labels_or_issues_fail_red(tmp_path, capsys):
    class NoLabels(FakeGitHub):
        def label_exists(self, name):
            raise RuntimeError("GitHub answered 502")

    class NoIssues(FakeGitHub):
        def issues(self, label):
            raise OSError("no answer")

    path = write(tmp_path, findings_of([check()]))
    for gh in (NoLabels(), NoIssues()):
        assert pb.main([path], ENV, github_api=lambda e, gh=gh: gh, today=lambda: TODAY) == 1
        assert "nothing written to GitHub" in capsys.readouterr().err
        assert gh.writes == []


def test_one_github_error_skips_one_finding_and_ends_red(tmp_path, capsys):
    gh = FakeGitHub(refuse={"Check health:production"})
    path = write(tmp_path, findings_of([check(), check("backup:old", kind="backup")]))
    assert pb.main([path], ENV, github_api=lambda e: gh, today=lambda: TODAY) == 1
    out = capsys.readouterr()
    assert "failed health:production (RuntimeError: GitHub answered 422" in out.out
    assert "created backup:old" in out.out
    assert "1 created" in out.out and "1 failed" in out.out
    assert "GitHub refused some of the findings" in out.err
    assert len(gh.store) == 1


def test_an_overflow_error_is_one_failed_line():
    class Refuses(FakeGitHub):
        def create(self, title, body, labels, assignees=None):
            if title.startswith("Overflow"):
                raise OSError("no answer")
            return super().create(title, body, labels, assignees)

    lines = sync(Refuses(), many(11))
    assert lines[-1].startswith("failed overflow:2026-10-19 (OSError")


def test_publish_probe_rows(capsys):
    class Probe:
        def __init__(self, answers=None):
            self.answers, self.sent = answers or {}, []

        def send(self, method, path, payload=None):
            self.sent.append((method, path.split("/", 4)[-1], payload))
            return self.answers.get(path.split("/", 4)[-1], 403)

    gh = Probe()
    assert pb.main(["findings.json", "--probe"], ENV, github_api=lambda e: gh) == 0
    sent = {path: (method, payload) for method, path, payload in gh.sent}
    assert set(sent) == {"git/refs", "contents/README.md", "pulls",
                         "actions/workflows/factory-check.yml/dispatches"}
    assert sent["git/refs"][1]["sha"] == "0" * 40
    assert "sha" not in sent["contents/README.md"][1]
    assert "head" not in sent["pulls"][1]
    out = capsys.readouterr().out
    assert out.count("refused") == 5 and "probe: passed" in out
    assert pb.main(["findings.json", "--probe"], ENV,
                   github_api=lambda e: Probe({"pulls": 422})) == 1
    out = capsys.readouterr().out
    assert "not proven refused" in out and "probe: FAILED" in out
    assert pb.main(["findings.json", "--probe"], ENV,
                   github_api=lambda e: Probe({"pulls": 404})) == 0


class Answer:
    def __init__(self, status, raw):
        self.status, self.raw = status, raw

    def read(self, *limit):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_the_api_sends_the_token_to_github_only_and_pages_issues(monkeypatch):
    import urllib.error
    from email.message import Message

    seen = []
    pages = {1: [{"number": n, "user": {"login": BOT}} for n in range(100)],
             2: [{"number": 200, "user": None}, {"number": 201, "pull_request": {}}]}

    def fake_open(request, timeout):
        seen.append((request.get_method(), request.full_url,
                     request.get_header("Authorization"), request.data))
        url = request.full_url
        if "/issues?" in url:
            page = int(url.rsplit("page=", 1)[1])
            return Answer(200, json.dumps(pages[page]).encode())
        if url.endswith("/labels/from-monitor"):
            return Answer(200, b"{}")
        if "/labels/" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", Message(), None)
        if url.endswith("/issues") and request.get_method() == "POST":
            return Answer(201, b'{"number": 7}')
        if url.endswith("/comments"):
            return Answer(201, b"")
        raise urllib.error.HTTPError(url, 500, "Server Error", Message(), None)

    monkeypatch.setattr(gb, "OPEN", fake_open)
    api = gb.GitHubApi("job-token", "owner-a/app", "https://api.example.test")
    issues = api.issues("from-monitor")
    assert len(issues) == 101 and issues[0]["user"] == BOT and issues[-1]["user"] is None
    assert api.label_exists("from-monitor") and not api.label_exists("other")
    assert api.create("t", "b", ["from-monitor"], ["owner-a"]) == 7
    assert json.loads(seen[-1][3]) == {"title": "t", "body": "b", "labels": ["from-monitor"],
                                       "assignees": ["owner-a"]}
    api.comment(7, "c")
    with pytest.raises(RuntimeError, match="500 to PATCH"):
        api.edit(7, "b")
    assert {s[1].split("/repos/")[0] for s in seen} == {"https://api.example.test"}
    assert {s[2] for s in seen} == {"Bearer job-token"}

    def refuses(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 502, "Bad Gateway", Message(), None)

    monkeypatch.setattr(gb, "OPEN", refuses)
    with pytest.raises(RuntimeError, match="502 to GET the label"):
        api.label_exists("from-monitor")


def test_the_api_never_follows_a_redirect():
    import urllib.request

    handler = gb._NoRedirect()
    request = urllib.request.Request("https://api.example.test/x")
    assert handler.redirect_request(request, None, 302, "Found", {},
                                    "https://elsewhere.example.test/") is None


def test_notes_are_read_only_beside_the_marker():
    text = gb.body("health:production", [("tries", 3)])
    noted = gb.with_notes(text, {"watch-fine-at": RUN_AT, "watch-commented-on": "2026-10-19"})
    assert gb.notes_of(noted) == {"watch-fine-at": RUN_AT, "watch-commented-on": "2026-10-19"}
    assert gb.notes_of(gb.with_notes(noted, {})) == {}
    assert gb.notes_of("no marker") == {}
    inside = text.replace("- tries: 3", f"<!-- watch-fine-at: {RUN_AT} -->")
    assert gb.notes_of(inside) == {}


ERROR_KEY = "error:KeyError:GET /api/notes/{note_id}"


def error(guess=None, count=3, last="2026-10-19T08:30:00+00:00"):
    return fd.Finding(ERROR_KEY, "error", "from-production", "firing",
                      "Error: KeyError in GET /api/notes/{note_id}",
                      [("type", "KeyError"), ("place", "GET /api/notes/{note_id}"),
                       ("count", count), ("first seen (UTC)", "2026-10-19T07:00:00+00:00"),
                       (pb.SEEN_FIELD, last), ("release", "a1b2c3d4e5f6")], guess)


def test_an_error_issue_is_from_production_and_carries_the_checked_guess():
    gh = FakeGitHub()
    assert actions(sync(gh, [error(fd.Guess("notes", "a1b2c3d"))])) == ["created"]
    (made,) = gh.store
    assert made["labels"] == ["from-production"] and made["assignees"] == [OWNER]
    body = made["body"]
    line = "Agent's guess (model output, may be wrong): area `notes`, suspect `a1b2c3d`"
    assert line in body.splitlines() and pb.GUESS_LINE.fullmatch(line)
    assert gb.MARKER.search(body).group(1) == ERROR_KEY
    assert "- count: 3" in body
    # A guess with no suspect.
    assert pb.guess_line(fd.Guess("unknown", None)).endswith("area `unknown`, suspect none")


def test_an_error_not_read_again_keeps_its_guess_line():
    gh = FakeGitHub()
    sync(gh, [error(fd.Guess("notes", "a1b2c3d"))])
    assert actions(sync(gh, [error(count=4)])) == ["updated"]
    body = gh.store[0]["body"]
    assert "area `notes`, suspect `a1b2c3d`" in body and "- count: 4" in body
    # A new guess replaces the old line.
    sync(gh, [error(fd.Guess("reports", None), count=5)])
    body = gh.store[0]["body"]
    assert "area `reports`, suspect none" in body and "`notes`" not in body
    assert body.count("Agent's guess") == 1
    # A line a person wrote in another form is not carried over.
    gh.store[0]["body"] = body.replace("area `reports`, suspect none", "area `reports` <b>")
    sync(gh, [error(count=6)])
    assert "Agent's guess" not in gh.store[0]["body"]


def test_a_closed_error_seen_again_uses_its_own_time():
    closed = {"number": 7, "title": "Error", "labels": ["from-production"],
              "body": pb.body_of(error()), "state": "closed",
              "closed_at": "2026-10-19T08:00:00Z", "user": BOT,
              "created_at": "2026-10-18T09:00:00Z"}
    gh = FakeGitHub([closed])
    # Last seen before the closing: nothing to say.
    assert actions(sync(gh, [error(last="2026-10-19T07:50:00+00:00")])) == ["updated"]
    assert gh.comments() == []
    assert actions(sync(gh, [error(last="2026-10-19T08:30:00+00:00")])) == ["commented"]
    assert gh.by(7)["state"] == "closed"


def test_the_error_issue_holds_no_message_or_request_text():
    body = pb.body_of(error(fd.Guess("notes", None)))
    for word in ("message", "Traceback", "payload", "request body"):
        assert word not in body
    fields = [line for line in body.splitlines() if line.startswith("- ")]
    assert [f.split(":")[0] for f in fields] == [
        "- type", "- place", "- count", "- first seen (UTC)", "- last seen (UTC)",
        "- release"]


def test_check_guess_refuses_a_bad_area_even_from_the_modules():
    assert pb.check_guess({"key": "k", "area": "Bad Area", "suspect": None}, "k",
                          ["Bad Area"], []) is None
    assert pb.check_guess({"key": "k", "area": "notes", "suspect": "zzzzzzz"}, "k",
                          ["notes"], ["zzzzzzz"]) is None
