"""The error-reading agent (deploy/watch/triage.py and its use in watch_read).

A fake model and a fake child process stand in for the real model; no test calls a model.
"""
from __future__ import annotations

import ast
import dataclasses
import importlib
import io
import json
import re
import subprocess
import sys
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fd = importlib.import_module("deploy.watch.findings")
pb = importlib.import_module("deploy.watch.publish")
triage = importlib.import_module("deploy.watch.triage")
wr = importlib.import_module("deploy.watch.watch_read")

MODEL = triage.ModelConfig(url="https://model.example.test/v1", name="fast-role",
                           key="model-key")
MODULES = ["accounts", "notes", "reports"]
COMMITS = [("a1b2c3d", "Fix the notes list"), ("b2c3d4e", "Add the reports page")]
SHAS = [sha for sha, _ in COMMITS]
REPO = "owner-a/app"
API = "https://api.example.test"
TODAY = date(2026, 10, 19)


def group(n=1, count=3):
    return triage.ErrorGroup(key=f"error:IndexError:GET /api/route{n}", kind="IndexError",
                             place=f"GET /api/route{n}", count=count,
                             last_at="2026-10-19T08:00:00+00:00")


def answer_for(g, area: str = "notes", suspect: str | None = "a1b2c3d"):
    return json.dumps({"key": g.key, "area": area, "suspect": suspect}).encode()


def error_row(key, count=3, last="2026-10-19T08:00:00+00:00"):
    return {"key": key, "count": count, "first_at": "2026-10-19T07:00:00+00:00",
            "last_at": last, "release": "a1b2c3d00000"}


class FakeChild:
    """Stands in for `python3 deploy/watch/triage.py`: records each call, answers in turn."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls: list[dict] = []

    def __call__(self, payload: bytes, env: dict[str, str]) -> bytes | None:
        self.calls.append({"payload": json.loads(payload), "env": dict(env)})
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def test_agent_environment_is_exactly_five_names(monkeypatch):
    seen = {}

    def fake_run(args, **kwargs):
        seen["args"], seen["kwargs"] = args, kwargs
        return subprocess.CompletedProcess(args, 0, stdout=answer_for(group()), stderr=b"")

    monkeypatch.setattr(wr.subprocess, "run", fake_run)
    monkeypatch.setenv("GITHUB_TOKEN", "job-token")
    monkeypatch.setenv("FEEDBACK_TOKEN", "read-token")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    guesses, calls = wr.run_triage([group()], MODEL, MODULES, COMMITS, calls_today=0)
    assert calls == 1 and guesses[group().key] == fd.Guess("notes", "a1b2c3d")
    env = seen["kwargs"]["env"]
    assert set(env) == {"PATH", "HOME", "APP_MODEL_URL", "APP_MODEL_NAME", "APP_MODEL_KEY"}
    assert env["APP_MODEL_URL"] == MODEL.url and env["APP_MODEL_KEY"] == MODEL.key
    assert seen["kwargs"]["timeout"] == 30
    assert seen["args"][-1].endswith("deploy/watch/triage.py")
    assert "job-token" not in json.dumps(seen["kwargs"], default=str)
    assert "read-token" not in json.dumps(seen["kwargs"], default=str)


def test_the_child_fails_and_times_out_to_no_guess(monkeypatch):
    def failed(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, stdout=answer_for(group()), stderr=b"")

    monkeypatch.setattr(wr.subprocess, "run", failed)
    assert wr.run_triage([group()], MODEL, MODULES, COMMITS, calls_today=0) == (
        {group().key: None}, 1)

    def slow(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(wr.subprocess, "run", slow)
    assert wr.run_triage([group()], MODEL, MODULES, COMMITS, calls_today=0) == (
        {group().key: None}, 1)


def test_prompt_holds_only_kind_place_counts_times_modules_commits():
    g = group()
    messages = triage.prompt(g, MODULES, COMMITS)
    text = json.dumps(messages)
    for part in (g.kind, g.place, str(g.count), g.last_at, g.key, *MODULES, *SHAS,
                 "Fix the notes list"):
        assert part in text
    # Only these fields reach the model: an error group has no room for request text.
    assert set(vars(g)) == {"key", "kind", "place", "count", "last_at"}
    sent = {}

    def post(url, headers, body, timeout):
        sent.update(url=url, headers=headers, body=json.loads(body), timeout=timeout)
        return json.dumps({"choices": [{"message": {"content": answer_for(g).decode()}}]})

    assert triage.ask(MODEL, g, MODULES, COMMITS, post=post) == {
        "key": g.key, "area": "notes", "suspect": "a1b2c3d"}
    assert sent["url"] == "https://model.example.test/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer model-key"
    assert sent["body"]["model"] == "fast-role" and "tools" not in sent["body"]
    assert sent["timeout"] == 30
    # No key: no Authorization header. An address that is not http(s): no call.
    keyless = triage.ModelConfig(url=MODEL.url, name=MODEL.name, key="")
    triage.ask(keyless, g, MODULES, COMMITS, post=post)
    assert "Authorization" not in sent["headers"]
    odd = triage.ModelConfig(url="file:///etc", name=MODEL.name, key="k")
    assert triage.ask(odd, g, MODULES, COMMITS, post=post) is None
    # The read job builds groups from error findings only: no other text reaches one.
    health = fd.Finding("health:production", "health", "from-monitor", "firing",
                        "Production health check failing", [("answer", "made-up text")])
    error = wr.check_errors({"errors": [error_row("error:IndexError:GET /x")]})[0]
    groups = wr.error_groups([health, error])
    assert [gr.key for gr in groups] == [error.key]
    assert "made-up text" not in json.dumps(triage.prompt(groups[0], MODULES, COMMITS))


def test_at_most_three_a_run_and_twenty_a_day():
    groups = [group(n) for n in range(5)]
    child = FakeChild([answer_for(g) for g in groups])
    guesses, calls = wr.run_triage(groups, MODEL, MODULES, COMMITS, calls_today=0,
                                   child=child)
    assert calls == 3 and len(child.calls) == 3
    assert set(guesses) == {g.key for g in groups[:3]}
    child = FakeChild([answer_for(g) for g in groups])
    guesses, calls = wr.run_triage(groups, MODEL, MODULES, COMMITS, calls_today=19,
                                   child=child)
    assert calls == 1 and len(child.calls) == 1
    guesses, calls = wr.run_triage(groups, MODEL, MODULES, COMMITS, calls_today=20,
                                   child=FakeChild([]))
    assert (guesses, calls) == ({}, 0)
    assert (wr.RUN_LIMIT, wr.DAY_LIMIT) == (3, 20)


def test_agent_garbage_answers_give_no_guess():
    """No guess, and the next group still runs."""
    groups = [group(n) for n in range(3)]
    garbage = [
        b"not json at all",
        json.dumps({"key": groups[0].key, "area": "notes", "suspect": None,
                    "pad": "x" * 4100}).encode(),                        # over 4 KB
        answer_for(groups[0]),                                            # another group's key
        answer_for(groups[0], suspect="fffffff"),                         # sha not given
        answer_for(groups[0], area="billing"),                            # not a module
        subprocess.TimeoutExpired("triage.py", 30),                       # a 31 s answer
        json.dumps(["a", "list"]).encode(),
        json.dumps({"key": groups[0].key, "area": "notes", "suspect": None,
                    "note": "free text"}).encode(),                      # an extra field
        None,                                                             # the child failed
    ]
    for bad in garbage:
        first = groups[1] if bad == garbage[2] else groups[0]
        child = FakeChild([bad, answer_for(groups[2], area="unknown", suspect=None)])
        guesses, calls = wr.run_triage([first, groups[2]], MODEL, MODULES, COMMITS,
                                       calls_today=0, child=child)
        assert guesses[first.key] is None, bad
        assert guesses[groups[2].key] == fd.Guess("unknown", None), bad
        assert calls == 2
    # The model side: ask gives None for an answer it cannot read.
    for content in ("no json", "{" + "x" * 3000 + "}", "[1, 2]"):
        def post(url, headers, body, timeout, content=content):
            return json.dumps({"choices": [{"message": {"content": content}}]})
        assert triage.ask(MODEL, groups[0], MODULES, COMMITS, post=post) is None
    for raw in ("not json", json.dumps({"choices": []}),
                json.dumps({"choices": [{"message": {"content": 7}}]})):
        assert triage.ask(MODEL, groups[0], MODULES, COMMITS,
                          post=lambda u, h, b, t, raw=raw: raw) is None
    fenced = "```json\n" + answer_for(groups[0]).decode() + "\n```"
    assert triage.ask(MODEL, groups[0], MODULES, COMMITS, post=lambda u, h, b, t: json.dumps(
        {"choices": [{"message": {"content": fenced}}]}))["area"] == "notes"

    def slow(url, headers, body, timeout):
        raise TimeoutError

    assert triage.ask(MODEL, groups[0], MODULES, COMMITS, post=slow) is None


def test_the_child_reads_the_group_and_prints_the_answer(monkeypatch, capsys):
    g = group()
    monkeypatch.setattr(triage, "ask", lambda model, gr, modules, commits: {
        "key": gr.key, "area": "notes", "suspect": None})
    payload = {"group": vars(g), "modules": MODULES, "commits": [list(c) for c in COMMITS]}
    env = {"APP_MODEL_URL": MODEL.url, "APP_MODEL_NAME": MODEL.name,
           "APP_MODEL_KEY": MODEL.key}
    assert triage.main(io.BytesIO(json.dumps(payload).encode()), env) == 0
    assert json.loads(capsys.readouterr().out) == {"key": g.key, "area": "notes",
                                                   "suspect": None}
    assert triage.main(io.BytesIO(json.dumps(payload).encode()), {}) == 0
    assert json.loads(capsys.readouterr().out) is None
    assert triage.main(io.BytesIO(b"not json"), env) == 0
    assert json.loads(capsys.readouterr().out) is None


def test_the_agent_runs_alone_as_a_script():
    """The real child: standard library only, no model set up, so it prints null."""
    done = subprocess.run([sys.executable, str(wr.TRIAGE)], capture_output=True, timeout=30,
                          input=json.dumps({"group": vars(group()), "modules": MODULES,
                                            "commits": []}).encode(),
                          env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}, check=False)
    assert done.returncode == 0 and json.loads(done.stdout) is None


def zipped(f) -> bytes:
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("findings.json", fd.dump(f))
    return raw.getvalue()


class ArtifactGitHub:
    """`runs` maps a run id to (event, repository, head repository, branch); by default each
    artifact's run is a scheduled run of this repository on main. Like a careless server it
    answers every known run whatever the query says, so the reader must check each one."""

    def __init__(self, artifacts, files, runs=None):
        self.repo = REPO
        self.artifacts, self.files = artifacts, files
        self.runs = runs if runs is not None else {
            a["workflow_run"]["id"]: ("schedule", REPO, REPO, "main") for a in artifacts}
        self.used: list[str] = []

    def get(self, path) -> Any:
        self.used.append("get")
        if "/actions/workflows/watch.yml/runs" in path:
            return {"workflow_runs": [
                {"id": n, "event": event, "head_branch": branch,
                 "repository": {"full_name": repo}, "head_repository": {"full_name": head}}
                for n, (event, repo, head, branch) in self.runs.items()]}
        assert path.startswith(f"/repos/{REPO}/actions/artifacts?name=findings")
        return {"artifacts": self.artifacts}

    def download(self, url):
        self.used.append("download")
        return self.files[url]


def artifact(n, created, expired=False, branch="main"):
    return {"id": n, "name": "findings", "expired": expired, "created_at": created,
            "archive_download_url": f"{API}/zip/{n}",
            "workflow_run": {"id": n, "head_branch": branch, "repository_id": 1,
                             "head_repository_id": 1}}


def run_findings(calls, items=()):
    return fd.Findings(1, "2026-10-19T09:00:00Z", None, calls, list(items), None, None, None,
                       [])


def test_calls_today_sums_todays_runs():
    arts = [artifact(3, "2026-10-19T10:00:00Z"), artifact(2, "2026-10-19T00:10:00Z"),
            artifact(9, "2026-10-19T00:05:00Z", branch="other"),
            artifact(8, "2026-10-19T00:04:00Z", expired=True),
            artifact(1, "2026-10-18T23:50:00Z")]
    files = {a["archive_download_url"]: zipped(run_findings(n)) for n, a in
             zip((2, 5, 7, 7, 11), arts, strict=True)}
    gh = ArtifactGitHub(arts, files)
    assert wr.calls_today(gh, TODAY) == 7
    assert set(gh.used) == {"get", "download"}
    # A file it cannot read counts as the day's whole limit: no call is made on a guess.
    files[arts[0]["archive_download_url"]] = b"not a zip"
    assert wr.calls_today(ArtifactGitHub(arts, files), TODAY) == wr.DAY_LIMIT

    class Down(ArtifactGitHub):
        def get(self, path):
            raise RuntimeError("GitHub answered 502 to GET")

    assert wr.calls_today(Down([], {}), TODAY) == wr.DAY_LIMIT
    assert wr.previous_counts(Down([], {})) == {}


def test_only_new_or_grown_groups_are_read():
    old = [dataclasses.replace(i, agent="now") for i in wr.check_errors({"errors": [
        error_row("error:IndexError:GET /a", 3), error_row("error:IndexError:GET /b", 1)]})]
    now = wr.check_errors({"errors": [
        error_row("error:IndexError:GET /a", 3),
        error_row("error:IndexError:GET /b", 2, "2026-10-19T09:00:00+00:00"),
        error_row("error:KeyError:GET /c", 1, "2026-10-19T09:10:00+00:00")]})
    arts = [artifact(2, "2026-10-19T08:50:00Z"), artifact(1, "2026-10-19T08:45:00Z")]
    gh = ArtifactGitHub(arts, {arts[0]["archive_download_url"]: b"not a zip",
                               arts[1]["archive_download_url"]: zipped(run_findings(0, old))})
    counts = wr.previous_counts(gh)
    picked = [g.key for g in wr.new_or_grown(wr.error_groups(now), counts)]
    assert picked == ["error:KeyError:GET /c", "error:IndexError:GET /b"]   # newest first
    assert wr.previous_counts(ArtifactGitHub([], {})) == {}


class Gh(ArtifactGitHub):
    def get(self, path) -> Any:
        self.used.append("get")
        if "/commits?" in path:
            return [{"sha": "a1b2c3d" + "0" * 33,
                     "commit": {"message": "Fix the notes list\n\nmore"}}]
        if path.endswith("/commits/main"):
            return {"sha": "a1b2c3d" + "0" * 33}
        if "artifacts" in path:
            return {"artifacts": []}
        return {"workflow_runs": []}


def test_read_all_puts_the_checked_guess_on_the_error():
    key = "error:IndexError:GET /api/notes/{note_id}"
    feedback = {"release": "a1b2c3d00000", "errors": [error_row(key)], "alerts": [],
                "last_backup_at": "2026-10-19T08:00:00Z", "last_offsite_at": None,
                "observe_heartbeat_at": None, "disk_free_bytes": None}

    def http(url, headers):
        if url.endswith("/api/health/ready"):
            return 200, json.dumps({"status": "ok", "release": "a1b2c3d00000"}).encode()
        return 200, json.dumps(feedback).encode()

    child = FakeChild([json.dumps({"key": key, "area": "notes", "suspect": "a1b2c3d"}).encode()])
    cfg = wr.ReadConfig("http://app.example.test:3040", "read-token",
                        "http://app.example.test:3040", REPO, wr.Service(),
                        wr.alert_map(Path("/nowhere")), MODEL)
    found = wr.read_all(cfg, http, Gh([], {}), lambda: datetime(2026, 10, 19, 12, tzinfo=UTC),
                        spacing=0, modules=MODULES, child=child)
    item = next(i for i in found.items if i.key == key)
    assert item.guess == fd.Guess("notes", "a1b2c3d") and found.triage_calls == 1
    assert item.label == "from-production"
    assert child.calls[0]["payload"]["commits"] == [["a1b2c3d", "Fix the notes list"]]
    assert child.calls[0]["payload"]["modules"] == MODULES
    assert fd.load(fd.dump(found)) == found
    # No model set up: the agent is not run, and nothing is asked of GitHub for it.
    plain = Gh([], {})
    found = wr.read_all(cfg.__class__(**{**vars(cfg), "model": None}), http, plain,
                        lambda: datetime(2026, 10, 19, 12, tzinfo=UTC), spacing=0,
                        modules=MODULES, child=FakeChild([]))
    assert found.triage_calls == 0 and all(i.guess is None for i in found.items)
    assert "download" not in plain.used


def test_module_names_are_the_backend_modules():
    names = wr.module_names()
    # A fresh project has no modules until its first one, so an empty list is fine.
    assert names == sorted(names)
    assert all(re.fullmatch(r"[a-z0-9_-]{1,40}", n) and not n.startswith("_") for n in names)
    assert names == sorted(p.name for p in wr.MODULES.iterdir()
                           if p.is_dir() and not p.name.startswith(("_", ".")))


def test_check_guess_is_the_publishers_rule():
    good = {"key": "error:x:y", "area": "notes", "suspect": "a1b2c3d"}
    assert pb.check_guess(good, "error:x:y", MODULES, SHAS) == fd.Guess("notes", "a1b2c3d")
    assert pb.check_guess({**good, "suspect": None}, "error:x:y", MODULES, SHAS) == \
        fd.Guess("notes", None)
    assert pb.check_guess({**good, "area": "unknown"}, "error:x:y", MODULES, SHAS) == \
        fd.Guess("unknown", "a1b2c3d")
    for bad in ({**good, "key": "error:x:z"}, {**good, "area": "Notes"},
                {**good, "suspect": "A1B2C3D"}, {**good, "suspect": 7},
                {**good, "extra": 1}, {"key": "error:x:y", "area": "notes"}, None, [1]):
        assert pb.check_guess(bad, "error:x:y", MODULES, SHAS) is None, bad


@pytest.mark.parametrize("env", [{}, {"APP_MODEL_URL": "", "APP_MODEL_NAME": "n",
                                      "APP_MODEL_KEY": "k"},
                                 {"APP_MODEL_URL": "http://m.example.test", "APP_MODEL_NAME": ""}])
def test_no_model_settings_is_no_model(env):
    assert triage.ModelConfig.from_env(env) is None


def test_calls_today_fails_closed_on_a_full_page():
    """One page of 100; GitHub's order is not relied on."""
    def few_runs(arts):
        """The artifacts share 50 runs, so the runs page itself is not full."""
        for a in arts:
            a["workflow_run"]["id"] %= 50
        return {a["workflow_run"]["id"]: ("schedule", REPO, REPO, "main") for a in arts}

    def page(times):
        arts = [artifact(n, t) for n, t in enumerate(times)]
        return ArtifactGitHub(arts, {a["archive_download_url"]: zipped(run_findings(0))
                                     for a in arts}, few_runs(arts))

    assert wr.calls_today(page(["2026-10-19T10:00:00Z"] * 100), TODAY) == wr.DAY_LIMIT
    assert wr.calls_today(page(["2026-10-18T10:00:00Z"] * 100), TODAY) == wr.DAY_LIMIT
    # A full page holding both days, in no order: the exact count.
    times = ["2026-10-18T10:00:00Z", "2026-10-19T01:00:00Z"] * 50
    arts = [artifact(n, t) for n, t in enumerate(times)]
    gh = ArtifactGitHub(arts, {a["archive_download_url"]: zipped(run_findings(
        1 if a["created_at"].startswith("2026-10-19") else 9)) for a in arts},
        few_runs(arts))
    assert wr.calls_today(gh, TODAY) == 50
    # Not full: nothing today is 0.
    assert wr.calls_today(page(["2026-10-18T10:00:00Z"] * 99), TODAY) == 0


def test_an_artifact_over_the_limit_is_refused(monkeypatch):
    arts = [artifact(1, "2026-10-19T10:00:00Z")]
    gh = ArtifactGitHub(arts, {arts[0]["archive_download_url"]: zipped(run_findings(2))})
    monkeypatch.setattr(wr.findings, "LIMIT_BYTES", 10)
    assert wr.calls_today(gh, TODAY) == wr.DAY_LIMIT


def test_the_reader_downloads_with_get_only_and_drops_the_token_on_redirect(monkeypatch):
    gh = importlib.import_module("deploy.watch.github")
    sent = []

    class Answer(io.BytesIO):
        status = 200

    def opener(request, timeout):
        sent.append((request.get_method(), request.full_url, dict(request.header_items())))
        if request.full_url.startswith(API):
            from email.message import Message
            hdrs = Message()
            hdrs["Location"] = "https://files.example.test/zip"
            raise wr.urllib.error.HTTPError(request.full_url, 302, "Found", hdrs, None)
        return Answer(b"zip-bytes")

    monkeypatch.setattr(gh, "OPEN", opener)
    reader = wr.GitHubReader("job-token", REPO, API)
    assert reader.download(f"{API}/zip/1") == b"zip-bytes"
    assert [m for m, _, _ in sent] == ["GET", "GET"]
    assert "job-token" in json.dumps(sent[0][2]) and "job-token" not in json.dumps(sent[1][2])
    with pytest.raises(RuntimeError, match="outside"):
        reader.download("https://elsewhere.example.test/zip/1")


def test_the_model_call_refuses_a_redirect_so_the_key_is_never_sent_on():
    """m4: `triage._NoRedirect` itself, and the opener built from it."""
    request = triage.urllib.request.Request(
        "https://model.example.test/v1", data=b"{}", headers={"Authorization": "Bearer key"},
        method="POST")
    handler = triage._NoRedirect()
    assert handler.redirect_request(request, None, 302, "Found", {},
                                    "https://elsewhere.example.test/") is None
    # Through a real opener: a 302 is an error, and nothing is requested at the new address.
    seen = []

    class Http(triage.urllib.request.HTTPHandler):
        def http_open(self, req):
            seen.append(req.full_url)
            from email.message import Message
            hdrs = Message()
            hdrs["Location"] = "http://elsewhere.example.test/"
            raise triage.urllib.error.HTTPError(req.full_url, 302, "Found", hdrs, None)

    opener = triage.urllib.request.build_opener(Http, triage._NoRedirect)
    with pytest.raises(triage.urllib.error.HTTPError):
        opener.open(triage.urllib.request.Request("http://model.example.test/v1", data=b"{}"))
    assert seen == ["http://model.example.test/v1"]


def test_no_model_name_in_any_file():
    """Roles only: the kit names the `fast` role and the APP_MODEL_* secrets, never a model,
    a model address or a context size."""
    files = [*sorted((ROOT / "deploy" / "watch").glob("*")),
             ROOT / ".github" / "workflows" / "watch.yml"]
    assert len(files) >= 6
    # The model-name patterns are the kit scanner's own (factory/tests/test_kit_names.py), read
    # from it so that this file names no model.
    scanner = ast.parse((ROOT / "factory" / "tests" / "test_kit_names.py").read_text())
    (models,) = [node.value for node in ast.walk(scanner) if isinstance(node, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "MODELS" for t in node.targets)]
    patterns = [c.value for c in ast.walk(models) if isinstance(c, ast.Constant)
                and isinstance(c.value, str)]
    assert len(patterns) >= 5
    model_name = re.compile("|".join(patterns), re.IGNORECASE)
    address = re.compile(r"https?://(?!(api\.github\.com|[\w.-]+\.example\.test|<))[\w.-]+")
    for path in files:
        if path.is_dir():
            continue
        text = path.read_text()
        assert not model_name.search(text), path.name
        assert not re.search(r"\b\d+k\s*(context|tokens)\b|context.{0,10}\d{4,}", text,
                             re.IGNORECASE), path.name
        for found in address.finditer(text):
            assert found.group(0) in ("https://", "http://"), (path.name, found.group(0))
    assert "`fast`" in (ROOT / "deploy" / "watch" / "triage.py").read_text()


def test_an_artifact_is_used_only_from_this_repositorys_schedule_or_dispatch_on_main():
    """M4: a fork's run, another event, or another branch cannot plant the findings."""
    arts = [artifact(1, "2026-10-19T01:00:00Z"), artifact(2, "2026-10-19T02:00:00Z"),
            artifact(3, "2026-10-19T03:00:00Z"), artifact(4, "2026-10-19T04:00:00Z"),
            artifact(5, "2026-10-19T05:00:00Z"), artifact(6, "2026-10-19T06:00:00Z"),
            artifact(7, "2026-10-19T07:00:00Z")]
    arts[6]["workflow_run"]["head_repository_id"] = 2          # the artifact says: a fork
    runs = {1: ("schedule", REPO, REPO, "main"),
            2: ("pull_request", REPO, REPO, "main"),
            3: ("schedule", REPO, "fork-owner/app", "main"),
            4: ("workflow_dispatch", REPO, REPO, "main"),
            5: ("schedule", REPO, REPO, "other"),
            7: ("schedule", REPO, REPO, "main")}               # 6 has no run at all
    files = {a["archive_download_url"]: zipped(run_findings(n)) for n, a in
             zip((1, 100, 100, 2, 100, 100, 100), arts, strict=True)}
    gh = ArtifactGitHub(arts, files, runs)
    assert wr.calls_today(gh, TODAY) == 3                      # only runs 1 and 4
    items = wr.check_errors({"errors": [error_row("error:IndexError:GET /a", 3)]})
    # The newest trusted run is the one `previous_counts` reads (run 4, not the fork's 7).
    only_four = {a["archive_download_url"]: zipped(run_findings(0, [
        replace_agent(items[0])])) for a in arts[3:4]}
    assert wr.previous_counts(ArtifactGitHub(arts, {**files, **only_four}, runs)) == {
        "error:IndexError:GET /a": 3}
    # GitHub cannot say which runs are this repository's: no call is made on a guess.

    class NoRuns(ArtifactGitHub):
        def get(self, path):
            if "/actions/workflows/" in path:
                raise RuntimeError("GitHub answered 502 to GET")
            return super().get(path)

    assert wr.calls_today(NoRuns(arts, files, runs), TODAY) == wr.DAY_LIMIT
    assert wr.previous_counts(NoRuns(arts, files, runs)) == {}


def test_a_full_page_of_runs_counts_the_day_as_used():
    """m1: one page of 100 runs for an event may hide some, so it fails closed like artifacts."""
    arts = [artifact(1, "2026-10-19T01:00:00Z")]
    files = {arts[0]["archive_download_url"]: zipped(run_findings(0))}
    runs = {n: ("schedule", REPO, REPO, "main") for n in range(1, wr.PAGE + 1)}
    assert wr.calls_today(ArtifactGitHub(arts, files, runs), TODAY) == wr.DAY_LIMIT
    assert wr.previous_counts(ArtifactGitHub(arts, files, runs)) == {}
    # One run short of a full page is read as usual.
    runs.popitem()
    assert wr.calls_today(ArtifactGitHub(arts, files, runs), TODAY) == 0


def test_a_run_of_another_repository_or_an_artifact_off_main_is_refused():
    """m3: the run's own `repository.full_name`, and the artifact's own `head_branch`."""
    arts = [artifact(1, "2026-10-19T01:00:00Z"), artifact(2, "2026-10-19T02:00:00Z"),
            artifact(3, "2026-10-19T03:00:00Z", branch="other")]
    files = {a["archive_download_url"]: zipped(run_findings(5)) for a in arts}
    runs = {1: ("schedule", REPO, REPO, "main"),
            2: ("schedule", "other-owner/app", REPO, "main"),
            3: ("schedule", REPO, REPO, "main")}   # the run says main, the artifact says other
    assert wr.calls_today(ArtifactGitHub(arts, files, runs), TODAY) == 5
    assert wr._own_runs(ArtifactGitHub(arts, files, runs)) == {1, 3}


def replace_agent(item, agent="now"):
    return dataclasses.replace(item, agent=agent)


@pytest.mark.parametrize("url", [
    "http://model.example.test/v1", "http://other-host.example.test/v1", "http://127.0.0.1.evil.test/v1",
    "http://localhost@evil.test/v1", "http://localhost:80@evil.test/", "ftp://m.test", "model",
    "HTTP://m.test/v1"])
def test_plain_http_only_to_this_host(url):
    """M6: the key is never sent over plain http to another host."""
    assert triage.url_problem(url)
    sent = []
    model = triage.ModelConfig(url=url, name="n", key="the-key")
    assert triage.ask(model, group(), MODULES, COMMITS,
                      post=lambda *a: sent.append(a) or "{}") is None
    assert sent == []


@pytest.mark.parametrize("url", [
    "https://model.example.test/v1", "http://127.0.0.1:8080/v1", "http://localhost/v1",
    "http://localhost:8080", "http://[::1]:8080/v1"])
def test_https_and_loopback_http_are_allowed(url):
    assert triage.url_problem(url) is None


def test_a_refused_model_address_runs_no_agent_and_the_findings_say_why():
    cfg = wr.ReadConfig("https://app.example.test", "read-token", "https://app.example.test",
                        REPO, wr.Service(), wr.alert_map(Path("/nowhere")),
                        triage.ModelConfig("http://model.example.test/v1", "n", "the-key"))
    feedback = {"release": "a1b2c3d00000", "errors": [error_row("error:IndexError:GET /x")],
                "alerts": [], "last_backup_at": "2026-10-19T08:00:00Z",
                "last_offsite_at": None, "observe_heartbeat_at": None,
                "disk_free_bytes": None}

    def http(url, headers):
        if url.endswith("/api/health/ready"):
            return 200, json.dumps({"status": "ok", "release": "a1b2c3d00000"}).encode()
        return 200, json.dumps(feedback).encode()

    child = FakeChild([])
    found = wr.read_all(cfg, http, Gh([], {}), lambda: datetime(2026, 10, 19, 12, tzinfo=UTC),
                        spacing=0, modules=MODULES, child=child)
    assert child.calls == [] and found.triage_calls == 0
    (item,) = [i for i in found.items if i.key == "observe:agent"]
    assert item.state == "not-run" and "http" in json.dumps(item.fields)
    raw = fd.dump(found).decode()
    assert "the-key" not in raw and "model.example.test" not in raw
    assert fd.load(raw.encode()) == found


def error_item(key="error:IndexError:GET /a", count=3, last="2026-10-19T08:00:00+00:00"):
    return wr.check_errors({"errors": [error_row(key, count, last)]})[0]


class WithCommits(ArtifactGitHub):
    def get(self, path):
        if "/commits?" in path:
            return []
        return super().get(path)


def test_a_group_beyond_the_runs_limit_is_not_counted_as_read():
    """M2: a group the agent did not read stays new until it is read."""
    keys = [f"error:IndexError:GET /r{n}" for n in range(4)]
    items = [error_item(k, 2, f"2026-10-19T08:0{n}:00+00:00") for n, k in enumerate(keys)]
    cfg = wr.ReadConfig("https://app.example.test", "t", "https://app.example.test", REPO,
                        wr.Service(), wr.alert_map(Path("/nowhere")), MODEL)
    now = lambda: datetime(2026, 10, 19, 12, tzinfo=UTC)  # noqa: E731
    child = FakeChild([json.dumps({"key": k, "area": "notes", "suspect": None}).encode()
                       for k in keys])
    first, calls = wr._agent(cfg, items, WithCommits([], {}), now, MODULES, child)
    assert calls == 3
    assert [i.agent for i in first] == ["no", "now", "now", "now"]   # newest three read
    # The next run sees the same counts: only the unread group is new.
    art = artifact(1, "2026-10-19T11:45:00Z")
    gh = WithCommits([art], {art["archive_download_url"]: zipped(run_findings(3, first))})
    assert wr.previous_counts(gh) == {k: 2 for k in keys[1:]}
    child = FakeChild([json.dumps({"key": keys[0], "area": "notes", "suspect": None}).encode()])
    second, calls = wr._agent(cfg, items, gh, now, MODULES, child)
    assert calls == 1 and [c["payload"]["group"]["key"] for c in child.calls] == [keys[0]]
    assert [i.agent for i in second] == ["now", "before", "before", "before"]


def test_a_failed_reread_clears_the_old_guess_but_an_unread_group_keeps_it():
    """M9: the line goes when the agent was asked again and gave no usable answer."""
    old = error_item(count=3)
    from_guess = dataclasses.replace(old, guess=fd.Guess("notes", "a1b2c3d"), agent="now")
    body = pb.body_of(from_guess)
    assert "area `notes`" in body
    for agent, kept in (("now", False), ("before", True), ("no", True)):
        item = dataclasses.replace(error_item(count=4), agent=agent)
        assert ("area `notes`" in pb.body_of(item, body)) is kept, agent
    # The schema: an item without `agent` (an older findings file) loads as "no".
    f = run_findings(0, [from_guess])
    data = json.loads(fd.dump(f))
    assert data["items"][0]["agent"] == "now"
    del data["items"][0]["agent"]
    assert fd.load(json.dumps(data).encode()).items[0].agent == "no"
    data["items"][0]["agent"] = "maybe"
    with pytest.raises(fd.FindingsError):
        fd.load(json.dumps(data).encode())
