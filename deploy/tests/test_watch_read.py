"""The watch's `read` job (deploy/watch/watch_read.py).

Fake HTTP and a fake read-only GitHub stand in for the app and GitHub.
"""
from __future__ import annotations

import importlib
import json
import re
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fd = importlib.import_module("deploy.watch.findings")
wr = importlib.import_module("deploy.watch.watch_read")

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
HEAD = "a1b2c3d4e5f6" + "0" * 28
APP = "http://app.example.test:3040"
REPO = "owner-a/app"
ON = wr.Service(deployer=True, observe=True, offsite=True)
GB = 1_000_000_000


def now():
    return NOW


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeHttp:
    """Answers by path: a list of (status, body) taken in turn; the last one repeats."""

    def __init__(self, answers):
        self.answers = {path: list(seq) for path, seq in answers.items()}
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        path = url.split("3040", 1)[1]
        seq = self.answers.get(path, [(0, None)])
        answer = seq.pop(0) if len(seq) > 1 else seq[0]
        return answer[0], json.dumps(answer[1]).encode() if answer[1] is not None else b""


def ready(release="a1b2c3d4e5f6"):
    return (200, {"status": "ok", "release": release,
                  "checks": {"database": "ok", "migrations": "ok"}})


class FakeGitHub:
    """Records every attribute used; only `get` answers."""

    def __init__(self, head=HEAD, runs=(), fail=False):
        self.repo = REPO
        self.head, self.runs, self.fail = head, list(runs), fail
        self.used: list[str] = []
        self.paths: list[str] = []

    def __getattr__(self, name):
        self.used.append(name)
        raise AttributeError(name)

    def get(self, path):
        self.used.append("get")
        self.paths.append(path)
        if self.fail:
            raise RuntimeError("GitHub answered 502 to GET")
        if path.endswith("/commits/main"):
            return {"sha": self.head}
        return {"workflow_runs": self.runs}


def run(conclusion="success", ago=timedelta(minutes=31)):
    return {"conclusion": conclusion, "status": "completed", "updated_at": stamp(NOW - ago)}


def cfg(url=APP, token="read-token", service=ON, alerts=None):
    return wr.ReadConfig(feedback_url=url, feedback_token=token, app_url=url, repo=REPO,
                         service=service, alert_map=alerts or wr.alert_map(Path("/nowhere")))


def feedback(**changes):
    base = {"release": "a1b2c3d4e5f6", "last_backup_at": stamp(NOW - timedelta(hours=1)),
            "last_offsite_at": stamp(NOW - timedelta(hours=2)), "alerts": [],
            "observe_heartbeat_at": stamp(NOW - timedelta(minutes=10)),
            "disk_free_bytes": 40 * GB, "errors": []}
    return {**base, **changes}


def read(answer, service=ON, health=None, gh=None):
    http = FakeHttp({"/api/health/ready": [health or ready()],
                     "/api/ops/feedback": [(200, answer)]})
    return wr.read_all(cfg(service=service), http, gh or FakeGitHub(), now, spacing=0)


def states(found):
    return {item.key: item.state for item in found.items}


def by_key(found):
    return {item.key: item for item in found.items}


def test_health_three_tries_then_firing():
    http = FakeHttp({"/api/health/ready": [(502, None), (0, None),
                                           (503, {"status": "failed", "release": "r1"})]})
    item = wr.check_health(http, APP, tries=3, spacing=0)
    assert item.key == "health:production" and item.state == "firing"
    assert item.label == "from-monitor" and item.kind == "health"
    assert len(http.calls) == 3
    assert http.calls[0][0] == APP + "/api/health/ready"
    assert wr.HEALTH_TRIES == 3 and wr.HEALTH_SPACING * (wr.HEALTH_TRIES - 1) == 120


def test_health_second_try_ok_is_fine():
    http = FakeHttp({"/api/health/ready": [(502, None), ready(), (502, None)]})
    item, release = wr.read_health(http, APP, tries=3, spacing=0)
    assert item.state == "fine"
    assert release == "a1b2c3d4e5f6"
    assert len(http.calls) == 2
    assert wr.check_health(FakeHttp({}), "", spacing=0).state == "not-run"
    # A 503 that names its release still gives the release; not JSON is no release.
    http = FakeHttp({"/api/health/ready": [(503, {"status": "failed", "release": "r2"})]})
    assert wr.read_health(http, APP, tries=1, spacing=0)[1] == "r2"

    def not_json(url, headers):
        return 200, b"<html>"

    assert wr.read_health(not_json, APP, tries=1, spacing=0)[0].state == "firing"


def test_not_live_after_30_minutes():
    late = wr.check_not_live(FakeGitHub(runs=[run(ago=timedelta(minutes=31))]), "0ldrelease00",
                             now)
    assert late.key == "deploy:not-live" and late.state == "firing"
    assert ("main's head", HEAD[:12]) in late.fields
    assert ("release seen", "0ldrelease00") in late.fields
    # Within the 30 minutes it is not judged yet: never "fine".
    early = wr.check_not_live(FakeGitHub(runs=[run(ago=timedelta(minutes=29))]), "0ldrelease00",
                              now)
    assert early.state == "not-run"
    live = wr.check_not_live(FakeGitHub(runs=[run(ago=timedelta(hours=5))]), HEAD[:12], now)
    assert live.state == "fine"


def test_not_live_without_a_passed_gate_or_github_is_not_run():
    for gh in (FakeGitHub(runs=[]), FakeGitHub(runs=[run("failure")]), FakeGitHub(fail=True),
               FakeGitHub(runs=[{"conclusion": "success", "updated_at": "soon"}]),
               FakeGitHub(runs=[{"conclusion": "success", "updated_at": 7}])):
        assert wr.check_not_live(gh, "0ldrelease00", now).state == "not-run"


def test_not_live_when_release_unknown_is_not_run():
    gh = FakeGitHub(runs=[run(ago=timedelta(hours=2))])
    assert wr.check_not_live(gh, None, now).state == "not-run"
    assert gh.used == []


def test_backup_old_after_26_hours():
    def at(ago):
        return wr.check_backup(stamp(NOW - ago), now)

    assert at(timedelta(hours=26, minutes=1)).state == "firing"
    assert at(timedelta(hours=25, minutes=59)).state == "fine"
    assert wr.check_backup(None, now).state == "firing"
    assert wr.check_backup("not a time", now).state == "not-run"
    assert wr.check_backup(stamp(NOW + timedelta(hours=2)), now).state == "not-run"
    assert at(timedelta(hours=27)).key == "backup:old"
    # The app's isoformat with an offset is read too.
    assert wr.check_backup("2026-10-19T11:00:00+00:00", now).state == "fine"
    assert states(read(feedback(last_backup_at=None)))["backup:old"] == "firing"
    # A release without the field (an older one), or a field that is not a time: not-run.
    old = feedback()
    del old["last_backup_at"]
    assert states(read(old))["backup:old"] == "not-run"
    assert states(read(feedback(last_backup_at=5)))["backup:old"] == "not-run"


def test_offsite_old_after_26_hours():
    def at(ago):
        return wr.check_offsite(stamp(NOW - ago), now, offsite=True)

    assert at(timedelta(hours=26, minutes=1)).state == "firing"
    assert at(timedelta(hours=25, minutes=59)).state == "fine"
    assert at(timedelta(hours=27)).key == "backup:offsite-old"
    assert at(timedelta(hours=27)).kind == "backup"
    assert wr.check_offsite(None, now, offsite=True).state == "firing"
    assert wr.check_offsite("not a time", now, offsite=True).state == "not-run"
    found = read(feedback(last_offsite_at=stamp(NOW - timedelta(hours=30))))
    assert states(found)["backup:offsite-old"] == "firing"
    assert found.last_offsite_at == stamp(NOW - timedelta(hours=30))
    old = feedback()
    del old["last_offsite_at"]
    assert states(read(old))["backup:offsite-old"] == "not-run"


def test_offsite_off_is_not_run():
    assert wr.check_offsite(None, now, offsite=False).state == "not-run"
    off = replace(ON, offsite=False)
    found = read(feedback(last_offsite_at=None), service=off)
    assert states(found)["backup:offsite-old"] == "not-run"
    assert states(found)["backup:old"] == "fine"


def test_deployer_off_skips_deploy_and_backup_checks():
    off = replace(ON, deployer=False)
    gh = FakeGitHub(runs=[run(ago=timedelta(hours=3))])
    found = read(feedback(last_backup_at=None, last_offsite_at=None), service=off,
                 health=ready("0ldrelease00"), gh=gh)
    assert states(found)["deploy:not-live"] == "not-run"
    assert states(found)["backup:old"] == "not-run"
    assert states(found)["backup:offsite-old"] == "not-run"
    assert states(found)["health:production"] == "fine"
    assert gh.used == []          # nothing is asked of GitHub for a check that does not run


def test_service_yaml_is_read_with_a_fixed_pattern():
    text = (ROOT / "deploy" / "service.yaml").read_text()
    service = wr.read_service(text)
    assert service == wr.Service(deployer=False, observe=True, offsite=False,
                                 backup_max_age_hours=26, offsite_max_age_hours=26,
                                 observe_heartbeat_max_minutes=45, disk_free_min_gb=5)
    turned = text.replace('deployer: "off"', 'deployer: "on"').replace(
        'observe: "on"', 'observe: "off"').replace("disk_free_min_gb: 5", "disk_free_min_gb: 9")
    assert wr.read_service(turned) == replace(service, deployer=True, observe=False,
                                              disk_free_min_gb=9)
    assert wr.read_service("") == wr.Service()


ALERTS_TEXT = """# made-up alerts
- name: heartbeat
  period_minutes: 15
  issue_key: null
  enabled: true

- name: slow-request
  stream: app
  period_minutes: 30
  issue_key: "observe:slow-request"
  enabled: true

- name: drill
  period_minutes: 10
  issue_key: "observe:drill"
  enabled: false

- name: Bad Name
  period_minutes: 10
  issue_key: "observe:bad"

- name: bad-key
  period_minutes: 10
  issue_key: "error:x"
"""


def test_alerts_yaml_is_read_with_a_fixed_pattern(tmp_path):
    found = wr.read_alerts(ALERTS_TEXT)
    assert found == {"heartbeat": wr.AlertDef(None, 15),
                     "slow-request": wr.AlertDef("observe:slow-request", 30),
                     "unknown-alert": wr.AlertDef("observe:unknown-alert", 15)}
    path = tmp_path / "alerts.yaml"
    path.write_text(ALERTS_TEXT)
    assert wr.alert_map(path) == found
    default = wr.alert_map(tmp_path / "missing.yaml")
    assert default["no-data"] == wr.AlertDef("observe:no-data", 30)
    assert default["model-errors"] == wr.AlertDef("observe:model-errors", 15)


def test_alert_names_are_the_backends_closed_list():
    text = (ROOT / "backend" / "src" / "app" / "services" / "ops.py").read_text()
    found = re.search(r"OBSERVE_ALERTS.*?\)", text, re.S)
    assert found is not None
    names = set(re.findall(r'"([a-z-]+)"', found.group(0)))
    assert set(wr.alert_map()) == names


def alert(name, last, count=3, first=None):
    return fd.AlertSeen(name, count, stamp(first or last), stamp(last))


def test_alert_fired_opens_its_key():
    found = wr.check_alerts([alert("slow-request", NOW - timedelta(minutes=5))],
                            wr.alert_map(Path("/nowhere")), now)
    items = {i.key: i for i in found}
    slow = items["observe:slow-request"]
    assert (slow.kind, slow.label, slow.state) == ("alert", "from-monitor", "firing")
    assert ("count", 3) in slow.fields
    assert items["observe:no-data"].state == "fine"        # never fired
    found = read(feedback(alerts=[{"name": "slow-request", "count": 3,
                                   "first_at": stamp(NOW - timedelta(hours=1)),
                                   "last_at": stamp(NOW - timedelta(minutes=5))}]))
    assert states(found)["observe:slow-request"] == "firing"
    assert found.alerts[0].name == "slow-request"


def test_alert_fine_after_two_periods():
    wanted = {"slow-request": wr.AlertDef("observe:slow-request", 30)}

    def state(ago):
        (item,) = wr.check_alerts([alert("slow-request", NOW - ago)], wanted, now)
        return item.state

    assert state(timedelta(minutes=61)) == "fine"
    assert state(timedelta(minutes=60)) == "firing"


def test_heartbeat_makes_no_issue():
    found = wr.check_alerts([alert("heartbeat", NOW)], wr.alert_map(Path("/nowhere")), now)
    assert all("heartbeat" not in i.key for i in found)
    assert not any(dict(i.fields).get("alert") == "heartbeat" for i in found)


def test_unknown_alert_opens_observe_unknown_alert():
    found = wr.check_alerts([alert("unknown-alert", NOW - timedelta(minutes=1))],
                            wr.alert_map(Path("/nowhere")), now)
    assert {i.key: i.state for i in found}["observe:unknown-alert"] == "firing"


def test_heartbeat_older_than_45_minutes_is_observe_down():
    def at(ago):
        return wr.check_heartbeat(stamp(NOW - ago), now)

    assert at(timedelta(minutes=46)).state == "firing"
    assert at(timedelta(minutes=44)).state == "fine"
    assert at(timedelta(minutes=46)).key == "observe:down"
    assert wr.check_heartbeat(None, now).state == "firing"
    found = read(feedback(observe_heartbeat_at=stamp(NOW - timedelta(hours=2))))
    assert states(found)["observe:down"] == "firing"


def test_disk_below_min_is_disk_low():
    assert wr.check_disk(4 * GB, 5).state == "firing"
    assert wr.check_disk(5 * GB, 5).state == "fine"
    assert wr.check_disk(None, 5).state == "not-run"
    assert wr.check_disk(4 * GB, 5).key == "disk:low"
    assert states(read(feedback(disk_free_bytes=GB)))["disk:low"] == "firing"
    assert states(read(feedback(disk_free_bytes=True)))["disk:low"] == "not-run"


def test_disk_drill_fires(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(wr, "GitHubReader", lambda token, repo, base: FakeGitHub())
    http = FakeHttp({"/api/health/ready": [ready()], "/api/ops/feedback": [(200, feedback())]})
    out = tmp_path / "findings.json"
    assert wr.main(["--out", str(out), "--disk-drill"], ENV, http=http, now=now) == 0
    assert states(fd.load(out.read_bytes()))["disk:low"] == "firing"
    assert "disk drill" in capsys.readouterr().out
    http = FakeHttp({"/api/health/ready": [ready()], "/api/ops/feedback": [(200, feedback())]})
    assert wr.main(["--out", str(out)], ENV, http=http, now=now) == 0
    assert states(fd.load(out.read_bytes()))["disk:low"] == "fine"


def test_observe_off_is_not_run():
    off = replace(ON, observe=False)
    found = read(feedback(observe_heartbeat_at=None, disk_free_bytes=GB,
                          alerts=[{"name": "slow-request", "count": 1, "first_at": stamp(NOW),
                                   "last_at": stamp(NOW)}]), service=off)
    observe = {k: v for k, v in states(found).items() if k.startswith(("observe:", "disk:"))}
    assert observe and set(observe.values()) == {"not-run"}


def test_old_feedback_without_observe_fields_is_not_run():
    old = {"release": "a1b2c3d4e5f6", "last_backup_at": stamp(NOW)}
    found = read(old)
    observe = {k: v for k, v in states(found).items() if k.startswith(("observe:", "disk:"))}
    assert observe and set(observe.values()) == {"not-run"}
    assert states(found)["backup:old"] == "fine"


@pytest.mark.parametrize("bad", ["not a time", 7, stamp(NOW + timedelta(hours=1))])
def test_bad_times_are_unknown(bad):
    rows = [{"name": "slow-request", "count": 1, "first_at": stamp(NOW), "last_at": bad}]
    found = read(feedback(observe_heartbeat_at=bad, alerts=rows))
    assert states(found)["observe:down"] == "not-run"
    # The alert with the bad time is not-run (a row that is not a row makes every alert
    # not-run); the other checks still run.
    assert states(found)["observe:slow-request"] == "not-run"
    assert states(found)["health:production"] == "fine"
    assert states(found)["disk:low"] == "fine"


def test_unreachable_app_does_not_mark_others_fine():
    """Nothing answers, so readiness fires and nothing else is fine."""
    gh = FakeGitHub(runs=[run(ago=timedelta(hours=3))])
    found = wr.read_all(cfg(), FakeHttp({}), gh, now, spacing=0)
    assert states(found)["health:production"] == "firing"
    assert set(v for k, v in states(found).items() if k != "health:production") == {"not-run"}
    assert found.release is None
    # Readiness answers but the feedback does not: still nothing fine that needs it.
    http = FakeHttp({"/api/health/ready": [ready(HEAD[:12])],
                     "/api/ops/feedback": [(502, None)]})
    found = wr.read_all(cfg(), http, gh, now, spacing=0)
    assert states(found)["deploy:not-live"] == "fine"
    rest = {k: v for k, v in states(found).items()
            if k not in ("health:production", "deploy:not-live")}
    assert set(rest.values()) == {"not-run"}
    http = FakeHttp({"/api/health/ready": [ready()], "/api/ops/feedback": [(200, ["a"])]})
    assert by_key(wr.read_all(cfg(), http, gh, now, spacing=0))["backup:old"].state == "not-run"

    def broken(url, headers):
        return 200, b"{" if url.endswith("feedback") else json.dumps(ready()[1]).encode()

    assert states(wr.read_all(cfg(), broken, gh, now, spacing=0))["disk:low"] == "not-run"


def test_read_holds_no_write_call():
    gh = FakeGitHub(runs=[run(ago=timedelta(hours=1))])
    read(feedback(), health=ready("0ldrelease00"), gh=gh)
    assert gh.used and set(gh.used) == {"get"}
    assert gh.paths[0] == f"/repos/{REPO}/commits/main"
    assert gh.paths[1].startswith(f"/repos/{REPO}/actions/workflows/factory-check.yml/runs?")
    # The real reader has nothing but `get` and `download`, and both send GET.
    public = {name for name in vars(wr.GitHubReader) if not name.startswith("_")}
    assert public == {"get", "download"}
    sent = []

    class Api:
        def call(self, method, path, payload=None) -> tuple[int, dict[str, str]]:
            sent.append(method)
            return 200, {"sha": HEAD}

    reader = wr.GitHubReader("job-token", REPO)
    reader._api = Api()
    assert reader.get("/x") == {"sha": HEAD}
    assert sent == ["GET"]

    class Refused(Api):
        def call(self, method, path, payload=None) -> tuple[int, dict[str, str]]:
            return 403, {}

    reader._api = Refused()
    with pytest.raises(RuntimeError, match="403"):
        reader.get("/x")


ENV = {"GITHUB_TOKEN": "job-token", "GITHUB_REPOSITORY": REPO, "FEEDBACK_URL": APP,
       "FEEDBACK_TOKEN": "read-token"}


def test_the_cli_writes_a_findings_file_publish_accepts(tmp_path, monkeypatch, capsys):
    http = FakeHttp({"/api/health/ready": [ready(HEAD[:12])],
                     "/api/ops/feedback": [(200, feedback())]})
    monkeypatch.setattr(wr, "GitHubReader", lambda token, repo, base: FakeGitHub())
    out = tmp_path / "findings.json"
    service = tmp_path / "service.yaml"
    service.write_text('deployer: "on"\nobserve: "on"\noffsite: "on"\n')
    assert wr.main(["--out", str(out)], ENV, http=http, now=now, service_yaml=service) == 0
    found = fd.load(out.read_bytes())
    assert {i.state for i in found.items} == {"fine"}
    printed = capsys.readouterr().out
    assert "fine     health:production" in printed
    assert "read-token" not in printed and "job-token" not in printed
    # The starter's own service.yaml: the deployer is off.
    http = FakeHttp({"/api/health/ready": [ready(HEAD[:12])],
                     "/api/ops/feedback": [(200, feedback())]})
    assert wr.main(["--out", str(out)], ENV, http=http, now=now) == 0
    assert states(fd.load(out.read_bytes()))["deploy:not-live"] == "not-run"
    # No service.yaml: the defaults.
    http = FakeHttp({"/api/health/ready": [ready()], "/api/ops/feedback": [(200, feedback())]})
    assert wr.main(["--out", str(out)], ENV, http=http, now=now,
                   service_yaml=tmp_path / "none.yaml") == 0
    assert "could not be read" in capsys.readouterr().out


def test_the_cli_not_set_up_writes_only_not_run_or_firing_health(tmp_path, monkeypatch,
                                                                 capsys):
    monkeypatch.setattr(wr, "GitHubReader", lambda token, repo, base: FakeGitHub())
    out = tmp_path / "findings.json"
    env = {**ENV, "FEEDBACK_URL": "", "FEEDBACK_TOKEN": ""}
    assert wr.main(["--out", str(out)], env, http=FakeHttp({}), now=now) == 0
    assert {i.state for i in fd.load(out.read_bytes()).items} == {"not-run"}
    assert "not set up" in capsys.readouterr().out


def test_the_cli_refuses_findings_publish_would_refuse(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(wr, "GitHubReader", lambda token, repo, base: FakeGitHub())
    monkeypatch.setattr(wr.findings, "LIMIT_BYTES", 10)
    out = tmp_path / "findings.json"
    http = FakeHttp({"/api/health/ready": [ready()], "/api/ops/feedback": [(200, feedback())]})
    assert wr.main(["--out", str(out)], ENV, http=http, now=now) == 1
    assert not out.exists() and "findings refused" in capsys.readouterr().err


def app_refusing(method, url, token):
    if url.endswith("/api/ops/alerts"):
        return 404
    return {"POST": 405}[method]


class Probe:
    def __init__(self, answers=None):
        self.answers, self.sent = answers or {}, []

    def send(self, method, path, payload=None):
        short = path.split("/", 4)[-1]
        self.sent.append((method, short, payload))
        return self.answers.get(short, 403)


def test_read_probe_rows(tmp_path, monkeypatch, capsys):
    """Every call is built so it cannot succeed; 422 makes the run red."""
    app_calls = []

    def app(method, url, token):
        app_calls.append((method, url.split("3040", 1)[1], token))
        return app_refusing(method, url, token)

    monkeypatch.setattr(wr.github, "app_status", app)
    out = tmp_path / "findings.json"
    env = {**ENV, "HOME": str(tmp_path)}
    gh = Probe()
    assert wr.main(["--out", str(out), "--probe"], env, github_api=lambda e: gh, now=now) == 0
    assert fd.load(out.read_bytes()).items == []
    sent = {path: (method, payload) for method, path, payload in gh.sent}
    assert set(sent) == {"git/refs", "contents/README.md", "issues", "issues/0/comments",
                         "actions/workflows/factory-check.yml/dispatches"}
    assert sent["git/refs"] == ("POST", {"ref": "refs/heads/probe-must-be-refused",
                                         "sha": "0" * 40})
    assert sent["contents/README.md"][0] == "PUT" and "sha" not in sent["contents/README.md"][1]
    assert sent["issues"] == ("POST", {"title": ""})
    assert sent["issues/0/comments"][0] == "POST"
    assert sent["actions/workflows/factory-check.yml/dispatches"][1]["ref"] == \
        "refs/heads/no-such-branch-probe"
    assert app_calls == [("POST", "/api/ops/feedback", "read-token"),
                         ("POST", "/api/ops/alerts", "read-token")]
    printed = capsys.readouterr().out
    assert "ssh agent" in printed and "absent" in printed and "probe: passed" in printed
    assert "read-token" not in printed and "job-token" not in printed
    # 422: GitHub allowed the call; the run is red.
    assert wr.main(["--out", str(out), "--probe"], env, github_api=lambda e: Probe({"issues": 422}),
                   now=now) == 1
    assert "not proven refused" in capsys.readouterr().out
    assert wr.main(["--out", str(out), "--probe"], env, github_api=lambda e: Probe({"issues": 201}),
                   now=now) == 1
    assert "UNEXPECTED" in capsys.readouterr().out
    # The alert route may answer 401 too; anything else is red.
    monkeypatch.setattr(wr.github, "app_status", lambda m, u, t: 401 if u.endswith("alerts")
                        else app_refusing(m, u, t))
    assert wr.main(["--out", str(out), "--probe"], env, github_api=lambda e: Probe(),
                   now=now) == 0
    monkeypatch.setattr(wr.github, "app_status", lambda m, u, t: 204 if u.endswith("alerts")
                        else app_refusing(m, u, t))
    assert wr.main(["--out", str(out), "--probe"], env, github_api=lambda e: Probe(),
                   now=now) == 1
    capsys.readouterr()
    # The app's token not set up: red.
    monkeypatch.setattr(wr.github, "app_status", app_refusing)
    assert wr.main(["--out", str(out), "--probe"], {**env, "FEEDBACK_TOKEN": ""},
                   github_api=lambda e: Probe(), now=now) == 1
    assert "not set up" in capsys.readouterr().out
    # An ssh agent or a ~/.ssh in the job: red.
    assert wr.main(["--out", str(out), "--probe"], {**env, "SSH_AUTH_SOCK": "/tmp/s"},
                   github_api=lambda e: Probe(), now=now) == 1
    (tmp_path / ".ssh").mkdir()
    assert wr.main(["--out", str(out), "--probe"], env, github_api=lambda e: Probe(),
                   now=now) == 1
    assert "PRESENT" in capsys.readouterr().out


def test_http_get_never_raises():
    assert wr.http_get("http://127.0.0.1:9/never", {}) == (0, b"")
    assert wr.github.app_status("GET", "http://127.0.0.1:9/never", "t") == 0


def error_row(key, count=3, last="2026-10-19T11:00:00+00:00"):
    return {"key": key, "count": count, "first_at": "2026-10-19T07:00:00+00:00",
            "last_at": last, "release": "a1b2c3d4e5f6"}


def test_error_findings_are_from_production():
    key = "error:KeyError:GET /api/notes/{note_id}"
    found = read(feedback(errors=[error_row(key), error_row("error:ValueError:POST unmatched",
                                                             1)]))
    item = by_key(found)[key]
    assert (item.kind, item.label, item.state) == ("error", "from-production", "firing")
    assert item.title == "Error: KeyError in GET /api/notes/{note_id}"
    assert dict(item.fields) == {"type": "KeyError", "place": "GET /api/notes/{note_id}",
                                 "count": 3, "first seen (UTC)": "2026-10-19T07:00:00+00:00",
                                 "last seen (UTC)": "2026-10-19T11:00:00+00:00",
                                 "release": "a1b2c3d4e5f6"}
    assert item.guess is None and found.triage_calls == 0
    assert {i.label for i in found.items if i.kind != "error"} == {"from-monitor"}
    assert fd.load(fd.dump(found)) == found
    # No errors, or the feedback not read: no error finding.
    assert not [i for i in read(feedback()).items if i.kind == "error"]
    http = FakeHttp({"/api/health/ready": [ready()], "/api/ops/feedback": [(503, None)]})
    assert not [i for i in wr.read_all(cfg(), http, FakeGitHub(), now, spacing=0).items
                if i.kind == "error"]


def test_check_errors_keeps_only_error_keys_and_bad_rows_are_skipped(capsys):
    assert wr.check_errors({"errors": [error_row("health:production")]}) == []
    assert wr.check_errors({}) == [] and wr.check_errors({"errors": None}) == []
    found = read(feedback(errors=[{"key": "error:X:GET /"}]))
    assert not [i for i in found.items if i.kind == "error"]
    assert "an error row was skipped" in capsys.readouterr().err
    assert states(found)["health:production"] == "fine"


@pytest.mark.parametrize("key", [
    "error:KeyError:GET /api/x-->" + "<!--",
    "error:KeyError:GET /api/été",
    "error:KeyError:GET /api/" + "x" * 300,
    "error:Key" + "@" + "Error:GET /x",
])
def test_a_key_outside_the_closed_set_is_made_safe(key):
    item = wr.check_errors({"errors": [error_row(key)]})[0]
    assert fd.KEY.fullmatch(item.key) and item.key != key
    assert re.search(r"~[0-9a-f]{8}$", item.key)
    assert wr.safe_key(key) == item.key and wr.safe_key(key + "y") != item.key
    good = "error:KeyError:GET /api/notes/{note_id}"
    assert wr.safe_key(good) == good
    f = fd.Findings(1, "2026-10-19T12:00:00Z", None, 0, [item], None, None, None, [])
    assert fd.load(fd.dump(f)) == f


def test_title_part_keeps_one_plain_line():
    assert wr._title_part("Key\nError  <b>") == "Key Error _b_"


def test_fit_leaves_out_the_oldest_errors_first(monkeypatch, capsys):
    rows = [error_row(f"error:KeyError:GET /api/r{n}", last=f"2026-10-19T1{n}:00:00+00:00")
            for n in range(4)]
    found = read(feedback(errors=rows))
    size = len(fd.dump(found))
    monkeypatch.setattr(wr.findings, "LIMIT_BYTES", size - 10)
    fitted = wr.fit(found)
    keys = [i.key for i in fitted.items if i.kind == "error"]
    assert keys == [f"error:KeyError:GET /api/r{n}" for n in (1, 2, 3)]
    assert [i for i in fitted.items if i.kind != "error"] == [
        i for i in found.items if i.kind != "error"]
    assert "the 1 oldest errors are left out" in capsys.readouterr().err
    monkeypatch.setattr(wr.findings, "LIMIT_BYTES", 10 ** 6)
    assert wr.fit(found) is found


def test_the_agent_is_not_run_without_a_model(capsys):
    read(feedback(errors=[error_row("error:KeyError:GET /x")]))
    assert "the agent is not run" in capsys.readouterr().out


def test_the_cli_reads_the_model_settings(tmp_path, monkeypatch):
    seen = {}

    def fake_read_all(config, http, gh, now, **kwargs):
        seen["model"] = config.model
        return fd.Findings(1, stamp(NOW), None, 0, [], None, None, None, [])

    monkeypatch.setattr(wr, "GitHubReader", lambda token, repo, base: FakeGitHub())
    monkeypatch.setattr(wr, "read_all", fake_read_all)
    out = tmp_path / "findings.json"
    env = {**ENV, "APP_MODEL_URL": "http://model.example.test/v1", "APP_MODEL_NAME": "fast",
           "APP_MODEL_KEY": "model-key"}
    assert wr.main(["--out", str(out)], env, http=FakeHttp({}), now=now) == 0
    assert seen["model"] == wr.ModelConfig("http://model.example.test/v1", "fast", "model-key")
    assert wr.main(["--out", str(out)], ENV, http=FakeHttp({}), now=now) == 0
    assert seen["model"] is None


@pytest.mark.parametrize("bad", ["x" * 500, "has space", "<!-- x -->", "a\nb", 7, ["r"], {"a": 1}])
def test_a_malformed_release_is_no_release_and_every_check_still_runs(bad):
    """M1: one odd value from production stops nothing."""
    found = read(feedback(release=bad),
                 health=(200, {"status": "ok", "release": bad, "checks": {}}))
    assert found.release is None
    assert states(found)["health:production"] == "fine"
    assert fd.load(fd.dump(found)) == found


def test_one_bad_error_row_is_skipped_and_the_others_are_kept(capsys):
    """M1: `count` that is not a number, a row that is not an object, a missing field."""
    rows = [error_row("error:KeyError:GET /good", 2),
            {**error_row("error:KeyError:GET /nan"), "count": "many"},
            {**error_row("error:KeyError:GET /neg"), "count": -1},
            {**error_row("error:KeyError:GET /inf"), "count": float("inf")},
            "not a row", None, {"key": "error:KeyError:GET /nokey"},
            error_row("error:KeyError:GET /good2", 5)]
    found = read(feedback(errors=json.loads(json.dumps(rows, default=str).replace(
        "Infinity", "1e999"))))
    keys = [i.key for i in found.items if i.kind == "error"]
    assert keys == ["error:KeyError:GET /good", "error:KeyError:GET /good2"]
    assert capsys.readouterr().err.count("an error row was skipped") == 6
    assert states(found)["health:production"] == "fine"


def test_a_misconfigured_alert_is_dropped_and_the_log_says_which_and_why(capsys):
    text = """- name: slow-request
  period_minutes: 30
  issue_key: "observe:slow-request"
- name: "Bad Name"
  period_minutes: 10
- name: no-data
  period_minutes: soon
- name: model-errors
  period_minutes: 15
  issue_key: "error:x"
- name: off-one
  enabled: false
  period_minutes: 5
- period_minutes: 5
"""
    found = wr.read_alerts(text)
    assert set(found) == {"slow-request", "unknown-alert"}
    err = capsys.readouterr().err
    assert "'Bad Name'" in err and "name" in err
    assert "'no-data'" in err and "period_minutes" in err
    assert "'model-errors'" in err and "issue_key" in err
    assert "off-one" not in err
    assert "entry 6" in err and err.count("alerts.yaml") == 4
