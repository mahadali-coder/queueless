"""`deploy/observe/apply.py`: what it makes in OpenObserve. A fake OpenObserve stands in;
nothing reaches a server and no port is bound. Every value is made up."""
import importlib.util
import io
import json
import re
import sys
import urllib.error
import urllib.parse
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
OBSERVE = ROOT / "deploy" / "observe"
ALERTS = OBSERVE / "alerts.yaml"
SERVICE_YAML = ROOT / "deploy" / "service.yaml"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


apply = load("observe_apply", OBSERVE / "apply.py")

ROOT_EMAIL = "root@example.test"
INGEST = "ingest@example.test"
ENV = {
    "ZO_ROOT_USER_EMAIL": ROOT_EMAIL,
    "ZO_ROOT_USER_PASSWORD": "Root-pass-Made-up-111",
    "OBSERVE_INGEST_USER": INGEST,
    "OBSERVE_INGEST_PASSWORD": "",
    "OBSERVE_ALERT_TOKEN": "t" * 64,
}
ENABLED = {"heartbeat", "no-data", "slow-request", "model-errors"}
SERVICE, STREAM = "demo", "app"


class FakeOO:
    """Just enough of OpenObserve's HTTP API, kept in dicts. Records every call."""

    def __init__(self, streams=None):
        self.users: dict[str, dict] = {}
        self.passwords: dict[str, str] = {}
        self.passcodes: dict[str, str] = {}
        self.streams: dict[tuple[str, str], int] = dict(streams or {})
        self.templates: dict[str, dict] = {}
        self.destinations: dict[str, dict] = {}
        self.alerts: dict[str, dict] = {}
        self.dashboards: dict[str, dict] = {}
        self.calls: list[tuple[str, str, object, object]] = []
        self.deleted: list[str] = []
        self.next_id = 0

    def _id(self):
        self.next_id += 1
        return f"id{self.next_id}"

    def call(self, method, path, body: Any = None, *, auth: Any = None) -> tuple[int, Any]:
        self.calls.append((method, path, body, auth))
        path, _, query = path.partition("?")
        kind = query.removeprefix("type=")
        parts = path.strip("/").split("/")
        match method, parts:
            case "GET", ["api", "default", "users"]:
                return 200, {"data": [{"email": e, "role": u["role"],
                                       "last_name": u.get("last_name", "")}
                                      for e, u in self.users.items()]}
            case "POST", ["api", "default", "users"]:
                email = body["email"].lower()  # OpenObserve keeps emails in lower case
                self.users[email] = dict(body, email=email)
                self.passwords[email] = body["password"]
                self.passcodes[email] = f"passcode-{self._id()}-made-up"
                return 200, {"code": 200}
            case "DELETE", ["api", "default", "users", email]:
                self.deleted.append(email)
                self.users.pop(urllib.parse.unquote(email).lower(), None)
                return 200, {"code": 200}
            case "GET", ["api", "default", "passcode"]:
                email, password = auth
                email = email.lower()
                if self.passwords.get(email) != password:
                    return 401, "Unauthorized Access"
                return 200, {"data": {"user": email, "passcode": self.passcodes[email]}}
            case "POST", ["api", "default", "v1", "logs"]:
                email, secret = auth
                email = email.lower()
                return (200, {}) if self.passcodes.get(email) == secret else (401, "")
            case "GET", ["api", "default", "streams"]:
                return 200, {"list": [{"name": n} for (n, t) in self.streams if t == kind]}
            case "GET", ["api", "default", "streams", name, "schema"]:
                return 200, {"settings": {"data_retention": self.streams[(name, kind)]}}
            case "POST", ["api", "default", "streams", name]:
                self.streams[(name, kind)] = body["settings"]["data_retention"]
                return 200, {"code": 200}
            case "PUT", ["api", "default", "streams", name, "settings"]:
                self.streams[(name, kind)] = body["data_retention"]
                return 200, {"code": 200}
            case "GET", ["api", "default", "alerts", ("templates" | "destinations") as what, name]:
                store = getattr(self, what)
                return (200, store[name]) if name in store else (404, {})
            case "POST", ["api", "default", "alerts", ("templates" | "destinations") as what]:
                getattr(self, what)[body["name"]] = dict(body)
                return 200, {"code": 200}
            case "PUT", ["api", "default", "alerts", ("templates" | "destinations") as what, name]:
                getattr(self, what)[name] = dict(body)
                return 200, {"code": 200}
            case "GET", ["api", "v2", "default", "alerts"]:
                return 200, {"list": [{"name": a["name"], "alert_id": i}
                                      for i, a in self.alerts.items()]}
            case "GET", ["api", "v2", "default", "alerts", alert_id]:
                return 200, self.alerts[alert_id]
            case "POST", ["api", "v2", "default", "alerts"]:
                self.alerts[self._id()] = dict(body)
                return 200, {"code": 200}
            case "PUT", ["api", "v2", "default", "alerts", alert_id]:
                self.alerts[alert_id] = dict(body)
                return 200, {"code": 200}
            case "GET", ["api", "default", "dashboards"]:
                return 200, {"dashboards": [{"dashboard_id": i, "title": d["title"]}
                                            for i, d in self.dashboards.items()]}
            case "GET", ["api", "default", "dashboards", dash_id]:
                # v1.1.0 wraps the board under its version and adds a hash; it also adds
                # keys inside panels (measured on the demo host).
                board = self.dashboards[dash_id]
                echoed = json.loads(json.dumps(board))
                for tab in echoed.get("tabs", []):
                    for panel in tab.get("panels", []):
                        panel["htmlContent"] = ""
                return 200, {"v5": dict(echoed, dashboardId=dash_id), "version": 5,
                             "hash": f"hash-{dash_id}-{len(json.dumps(board))}"}
            case "POST", ["api", "default", "dashboards"]:
                self.dashboards[self._id()] = dict(body)
                return 200, {"code": 200}
            case "PUT", ["api", "default", "dashboards", dash_id]:
                board = self.dashboards[dash_id]
                if query != f"hash=hash-{dash_id}-{len(json.dumps(board))}":
                    return 500, {"message": "missing or invalid hash value"}
                self.dashboards[dash_id] = dict(body)
                return 200, {"code": 200}
        raise AssertionError(f"unexpected call {method} {path}")


def wanted(env=None, facts=None, p95=20):
    return apply.wanted(ALERTS, env or ENV, facts or apply.FACTS, service=SERVICE,
                        stream=STREAM, request_p95_seconds=p95)


def apply_once(oo, env=None, saved=None):
    want = wanted(env)
    found = apply.read_current(oo, want)
    return apply.run(oo, apply.changes(found, want),
                     save_passcode=(saved.append if saved is not None else None))


def env_file(tmp_path, **changes):
    path = tmp_path / "observe.env"
    path.write_text("".join(f"{k}={v}\n" for k, v in {**ENV, **changes}.items()))
    path.chmod(0o600)
    return path


def main(path, oo, *extra):
    return apply.main(["--env", str(path), "--alerts", str(ALERTS), "--service", SERVICE,
                       "--stream", STREAM, *extra], client=lambda url, root: oo)


def test_second_run_changes_nothing(capsys):
    oo = FakeOO()
    saved: list[str] = []
    first = apply_once(oo, saved=saved)
    assert first and all(line.endswith(" created") for line in first)
    env = dict(ENV, OBSERVE_INGEST_PASSWORD=saved[0])
    second = apply_once(oo, env)
    assert [line.rsplit(" ", 1)[0] for line in second] == [
        line.rsplit(" ", 1)[0] for line in first]
    assert all(line.endswith(" same") for line in second)
    count = len(oo.calls)
    apply_once(oo, env)
    assert all(c[0] == "GET" or c[1].startswith("/api/default/v1/logs")
               for c in oo.calls[count:])
    assert "same" in capsys.readouterr().out


def test_alerts_have_the_destination():
    oo = FakeOO()
    apply_once(oo)
    assert oo.templates["app-alerts"]["body"] == '{"alert": "{alert_name}"}'
    destination = oo.destinations["app-alerts"]
    assert destination["url"] == "http://backend:8020/ops/alerts"
    assert destination["method"] == "post" and destination["type"] == "http"
    assert destination["headers"] == {"Authorization": "Bearer " + "t" * 64}
    assert destination["template"] == "app-alerts"
    assert {a["name"] for a in oo.alerts.values()} == ENABLED
    assert all(a["destinations"] == ["app-alerts"] for a in oo.alerts.values())


def test_retention_per_stream():
    oo = FakeOO(streams={("app", "logs"): 7})
    lines = apply_once(oo)
    assert "stream app/logs updated" in lines
    assert "stream app/traces created" in lines
    assert oo.streams == {("app", "logs"): 30, ("app", "traces"): 30}
    assert not any("metrics" in c[1] and c[0] != "GET" for c in oo.calls)
    service_yaml = SERVICE_YAML.read_text()
    assert re.search(r"^  observe_retention_days: 30\b", service_yaml, re.M)
    assert set(apply.retention(STREAM).values()) == {30}


def test_only_enabled_alerts_applied():
    oo = FakeOO()
    apply_once(oo)
    assert all(a["enabled"] is True for a in oo.alerts.values())
    by_name = {a["name"]: a for a in oo.alerts.values()}
    assert by_name["heartbeat"]["trigger_condition"]["period"] == 15
    assert by_name["no-data"]["query_condition"]["sql"].endswith("HAVING count(*) = 0")
    no_zero = apply.Facts(ingest_form="passcode", ingest_role="admin",
                          name_placeholder="{alert_name}", zero_count_alert=False)
    assert set(wanted(facts=no_zero).alerts) == ENABLED - {"no-data"}


def test_service_and_stream_are_filled_in():
    want = wanted()
    text = json.dumps([want.alerts, want.dashboards])
    assert "{stream}" not in text and "{service}" not in text and "{request_p95" not in text
    for body in want.alerts.values():
        assert body["stream_name"] == "app" and body["stream_type"] == "traces"
        assert 'FROM \\"app\\"' in json.dumps(body["query_condition"]["sql"])
        if body["name"] != "heartbeat":
            assert "service_name = 'demo'" in body["query_condition"]["sql"]
    assert list(want.dashboards) == ["demo"]


@pytest.mark.parametrize("service, stream", [("Demo", "app"), ("x'--", "app"), ("", "app"),
                                             ("demo", "a b"), ("demo", 'a"b'), ("demo", "")])
def test_service_and_stream_must_be_plain(tmp_path, capsys, service, stream):
    oo = FakeOO()
    code = apply.main(["--env", str(env_file(tmp_path)), "--alerts", str(ALERTS),
                       "--service", service, "--stream", stream], client=lambda u, r: oo)
    assert code == 2 and oo.calls == []
    assert "plain" in capsys.readouterr().err


def test_slow_request_limit_from_service_yaml(tmp_path):
    text = SERVICE_YAML.read_text()
    found = re.search(r"^  request_p95_seconds: (\d+)", text, re.M)
    assert found
    seconds = int(found.group(1))
    assert apply.request_p95_seconds(SERVICE_YAML) == seconds
    slow = wanted(p95=seconds).alerts["slow-request"]["query_condition"]["sql"]
    assert f"> {seconds * 1_000_000}" in slow and "http_route IS NOT NULL" in slow
    assert "> 7000000" in wanted(p95=7).alerts["slow-request"]["query_condition"]["sql"]
    errors = wanted().alerts["model-errors"]["query_condition"]["sql"]
    assert "app_model_use IS NOT NULL AND error_type IS NOT NULL HAVING count(*) > 3" in errors
    # main reads the file named by --service-yaml; one without the target stops.
    other = tmp_path / "service.yaml"
    other.write_text("service: demo\ntargets:\n  request_p95_seconds: 3   # seconds\n")
    assert apply.request_p95_seconds(other) == 3
    oo = FakeOO()
    assert main(env_file(tmp_path), oo, "--service-yaml", str(other)) == 0
    sql = next(a for a in oo.alerts.values() if a["name"] == "slow-request")
    assert "> 3000000" in sql["query_condition"]["sql"]
    other.write_text("service: demo\n")
    assert main(env_file(tmp_path), FakeOO(), "--service-yaml", str(other)) == 2


def test_makes_the_measured_ingest_form():
    oo = FakeOO()
    saved: list[str] = []
    lines = apply_once(oo, saved=saved)
    assert "user ingest created" in lines
    user = oo.users[INGEST]
    assert user["role"] == "admin" and user["last_name"] == "ingest"
    # The passcode of that admin user, read as that user, is the only thing kept.
    assert saved == [oo.passcodes[INGEST]]
    login = oo.passwords[INGEST]
    assert login not in saved and len(login) >= 24
    assert list(oo.users) == [INGEST]


def test_second_run_keeps_the_passcode():
    oo = FakeOO()
    saved: list[str] = []
    apply_once(oo, saved=saved)
    again: list[str] = []
    lines = apply_once(oo, dict(ENV, OBSERVE_INGEST_PASSWORD=saved[0]), saved=again)
    assert "user ingest same" in lines and again == []
    assert oo.passcodes[INGEST] == saved[0]
    assert not any(c[0] == "DELETE" for c in oo.calls)


@pytest.mark.parametrize("status", [401, 403])
def test_a_passcode_that_does_not_work_stops_and_keeps_the_user(status):
    """A set OBSERVE_INGEST_PASSWORD is never replaced: only an empty one makes a new user."""
    oo = OddCheck(status)
    apply_once(oo, saved=[])
    passcode = oo.passcodes[INGEST]
    with pytest.raises(apply.ApplyError) as error:
        apply_once(oo, dict(ENV, OBSERVE_INGEST_PASSWORD="old-made-up"), saved=[])
    assert "empty OBSERVE_INGEST_PASSWORD" in str(error.value)
    assert "old-made-up" not in str(error.value)
    assert not any(c[0] in ("DELETE", "PUT") for c in oo.calls)
    assert oo.passcodes[INGEST] == passcode


def test_a_changed_role_stops_too():
    oo = FakeOO()
    saved: list[str] = []
    apply_once(oo, saved=saved)
    oo.users[INGEST]["role"] = "viewer"
    with pytest.raises(apply.ApplyError):
        apply_once(oo, dict(ENV, OBSERVE_INGEST_PASSWORD=saved[0]))
    assert not any(c[0] == "DELETE" for c in oo.calls)


def test_an_empty_passcode_makes_the_user_again():
    oo = FakeOO()
    first: list[str] = []
    apply_once(oo, saved=first)
    saved: list[str] = []
    lines = apply_once(oo, ENV, saved=saved)
    assert "user ingest updated" in lines
    assert saved == [oo.passcodes[INGEST]] and saved != first
    assert [c[1] for c in oo.calls if c[0] == "DELETE"] == [f"/api/default/users/{INGEST}"]


def test_never_deletes_a_user_apply_did_not_make():
    oo = FakeOO()
    oo.users[INGEST] = {"email": INGEST, "role": "admin", "last_name": "Someone"}
    with pytest.raises(apply.ApplyError) as error:
        apply_once(oo, saved=[])
    assert "not made by apply.py" in str(error.value)
    assert not any(c[0] == "DELETE" for c in oo.calls)


def test_the_ingest_user_is_never_the_root_user(tmp_path, capsys):
    made = []
    for root in (INGEST, INGEST.upper()):
        path = env_file(tmp_path, ZO_ROOT_USER_EMAIL=root)
        code = apply.main(["--env", str(path), "--alerts", str(ALERTS), "--service", SERVICE,
                           "--stream", STREAM], client=lambda u, r: made.append(u) or FakeOO())
        assert code == 2
        assert "root user" in capsys.readouterr().err
    assert made == []


def test_missing_settings_are_named(tmp_path, capsys):
    path = env_file(tmp_path, OBSERVE_ALERT_TOKEN="")
    assert main(path, FakeOO()) == 2
    err = capsys.readouterr().err
    assert "OBSERVE_ALERT_TOKEN" in err and ENV["ZO_ROOT_USER_PASSWORD"] not in err


def test_no_credential_in_output(tmp_path, capsys):
    path = env_file(tmp_path)
    oo = FakeOO()
    assert main(path, oo) == 0
    out = capsys.readouterr()
    passcode = oo.passcodes[INGEST]
    secrets = [v for v in ENV.values() if len(v) > 3] + [passcode, oo.passwords[INGEST]]
    for secret in secrets:
        assert secret not in out.out and secret not in out.err
    assert all(re.fullmatch(r"[a-z]+ [\w/.-]+ (created|updated|same)", line)
               for line in out.out.splitlines())
    assert "OBSERVE_INGEST_PASSWORD in observe.env" in out.err
    # The passcode went into observe.env (the owner's file, still -rw-------) and nowhere else.
    text = path.read_text()
    assert f"OBSERVE_INGEST_PASSWORD={passcode}\n" in text
    assert path.stat().st_mode & 0o777 == 0o600
    # A second run through main reads it back and keeps it.
    assert main(path, oo) == 0
    assert path.read_text() == text
    assert "user ingest same" in capsys.readouterr().out


def test_save_env_value_adds_a_missing_line(tmp_path):
    path = tmp_path / "observe.env"
    path.write_text("# a comment\nA=1\n")
    path.chmod(0o644)
    apply.save_env_value(path, "B", "made-up")
    assert path.read_text() == "# a comment\nA=1\nB=made-up\n"
    assert path.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["observe.env"]


def test_closed_list_equals_alerts_yaml_plus_unknown_alert():
    source = (ROOT / "backend" / "src" / "app" / "services" / "ops.py").read_text()
    block = re.search(r"OBSERVE_ALERTS[^{]*\{(.*?)\}", source, re.S)
    assert block
    backend = set(re.findall(r'"([\w-]+)"', block.group(1)))
    assert backend == {a.name for a in apply.load_alerts(ALERTS)} | {"unknown-alert"}


def test_alerts_table():
    table = {a.name: (a.issue_key, a.period_minutes, a.threshold, a.enabled)
             for a in apply.load_alerts(ALERTS)}
    assert table == {
        "heartbeat": (None, 15, 1, True),
        "no-data": ("observe:no-data", 30, 1, True),
        "slow-request": ("observe:slow-request", 30, 1, True),
        "model-errors": ("observe:model-errors", 15, 1, True),
    }


@pytest.mark.parametrize("text, problem", [
    ("  name: x\n", "before the first alert"),
    ("- name: x\nnot a line\n", "not a plain line"),
    ("- name: {x}\n", "not a plain value"),
])
def test_alerts_yaml_is_the_plain_subset(tmp_path, text, problem):
    path = tmp_path / "alerts.yaml"
    path.write_text(text)
    with pytest.raises(ValueError, match=problem):
        apply.load_alerts(path)


def test_dashboard_is_json_on_the_app_stream():
    raw = (OBSERVE / "dashboards" / "app.json").read_text()
    board = json.loads(raw)
    assert board["title"] == "{service}"
    filled = wanted().dashboards["demo"]
    assert filled["title"] == "demo"
    queries = [q for tab in filled["tabs"] for panel in tab["panels"] for q in panel["queries"]]
    assert queries and all('FROM "app"' in q["query"] for q in queries)
    assert all(q["fields"]["stream"] == "app" for q in queries)


def test_dashboard_has_the_query_shape_openobserve_takes():
    # OpenObserve v1.1.0 answers 422 to a filter that is a list and to a query without
    # config.promql_legend (measured on the demo host, 26 Oct).
    board = json.loads((OBSERVE / "dashboards" / "app.json").read_text())
    queries = [q for tab in board["tabs"] for panel in tab["panels"] for q in panel["queries"]]
    assert queries
    for q in queries:
        assert q["fields"]["filter"] == {"filterType": "group", "logicalOperator": "AND",
                                         "conditions": []}
        assert q["config"]["promql_legend"] == ""


def test_a_refused_call_stops_with_its_kind_and_name_only():
    class Refusing(FakeOO):
        def call(self, method, path, body: Any = None, *, auth: Any = None) -> tuple[int, Any]:
            if method == "POST" and "/alerts/destinations" in path:
                return 400, {"message": "Bearer " + "t" * 64}
            return super().call(method, path, body, auth=auth)

    with pytest.raises(apply.ApplyError) as error:
        apply_once(Refusing())
    assert str(error.value) == "destination app-alerts: OpenObserve answered 400"


def test_updates_what_differs():
    oo = FakeOO()
    saved: list[str] = []
    apply_once(oo, saved=saved)
    oo.destinations["app-alerts"]["url"] = "http://elsewhere.example.test/"
    oo.templates["app-alerts"]["body"] = "{}"
    (alert_id,) = [i for i, a in oo.alerts.items() if a["name"] == "heartbeat"]
    oo.alerts[alert_id]["enabled"] = False
    (dash_id,) = list(oo.dashboards)
    oo.dashboards[dash_id]["title"] = "demo"
    oo.dashboards[dash_id]["tabs"] = []
    lines = apply_once(oo, dict(ENV, OBSERVE_INGEST_PASSWORD=saved[0]))
    for line in ("destination app-alerts updated", "template app-alerts updated",
                 "alert heartbeat updated", "dashboard demo updated"):
        assert line in lines
    assert oo.alerts[alert_id]["enabled"] is True
    assert oo.destinations["app-alerts"]["url"] == "http://backend:8020/ops/alerts"
    assert oo.dashboards[dash_id]["tabs"]


def test_no_passcode_from_openobserve_stops():
    class NoPasscode(FakeOO):
        def call(self, method, path, body: Any = None, *, auth: Any = None) -> tuple[int, Any]:
            if path == "/api/default/passcode":
                return 200, {"data": {}}
            return super().call(method, path, body, auth=auth)

    saved: list[str] = []
    with pytest.raises(apply.ApplyError, match="gave no passcode"):
        apply_once(NoPasscode(), saved=saved)
    assert saved == []


class OddCheck(FakeOO):
    """Answers the empty-batch passcode check with a fixed status, whatever the passcode."""

    def __init__(self, status):
        super().__init__()
        self.status = status

    def call(self, method, path, body: Any = None, *, auth: Any = None) -> tuple[int, Any]:
        if method == "POST" and path == "/api/default/v1/logs" and self.users:
            self.calls.append((method, path, body, auth))
            return self.status, ""
        return super().call(method, path, body, auth=auth)


@pytest.mark.parametrize("status", [400, 404, 500, 503])
def test_an_odd_passcode_check_stops_and_keeps_the_user(status):
    oo = OddCheck(status)
    saved: list[str] = []
    apply_once(oo, saved=saved)
    passcode = oo.passcodes[INGEST]
    with pytest.raises(apply.ApplyError) as error:
        apply_once(oo, dict(ENV, OBSERVE_INGEST_PASSWORD=saved[0]))
    assert str(error.value) == f"user ingest: OpenObserve answered {status} to the passcode check"
    assert not any(c[0] == "DELETE" for c in oo.calls)
    assert oo.passcodes[INGEST] == passcode


def test_an_error_in_main_is_one_line(tmp_path, capsys):
    class Refusing(FakeOO):
        def call(self, method, path, body: Any = None, *, auth: Any = None) -> tuple[int, Any]:
            if method == "POST" and "/alerts/templates" in path:
                return 500, None
            return super().call(method, path, body, auth=auth)

    assert main(env_file(tmp_path), Refusing()) == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "apply: template app-alerts: OpenObserve answered 500")


# --- the HTTP client, with its opener replaced: no socket is opened


class Answer(io.BytesIO):
    def __init__(self, status, raw):
        super().__init__(raw)
        self.status = status


def client_with(opener):
    client = apply.HttpClient("http://127.0.0.1:5080/", ("root@example.test", "made-up"))
    client.open = opener
    return client


def test_http_client_sends_basic_auth_and_json():
    seen = []

    def opener(request, timeout):
        seen.append((request.full_url, request.get_method(), request.headers, request.data,
                     timeout))
        return Answer(200, b'{"ok": true}')

    client = client_with(opener)
    assert client.call("POST", "/api/x", {"a": 1}) == (200, {"ok": True})
    url, method, headers, data, timeout = seen[0]
    assert (url, method, data, timeout) == ("http://127.0.0.1:5080/api/x", "POST", b'{"a": 1}',
                                            apply.HTTP_TIMEOUT)
    assert headers["Authorization"].startswith("Basic ")
    client.call("GET", "/api/y", auth=("other@example.test", "p"))
    assert seen[1][3] is None and seen[1][2]["Authorization"] != headers["Authorization"]


def test_http_client_answers_and_errors():
    def http_error(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "no", Message(), None)

    assert client_with(http_error).call("GET", "/x") == (403, None)
    assert client_with(lambda r, timeout: Answer(200, b"not json")).call("GET", "/x") == (
        200, None)
    assert client_with(lambda r, timeout: Answer(204, b"")).call("GET", "/x") == (204, None)


@pytest.mark.parametrize("error", [urllib.error.URLError("refused"), ConnectionRefusedError(),
                                   TimeoutError()])
def test_openobserve_not_reachable_is_one_line(tmp_path, capsys, monkeypatch, error):
    def opener(request, timeout):
        raise error

    monkeypatch.setattr(apply.HttpClient, "__init__", lambda self, url, root: (
        setattr(self, "url", url), setattr(self, "root", root), setattr(self, "open", opener),
        None)[-1])
    code = apply.main(["--env", str(env_file(tmp_path)), "--alerts", str(ALERTS),
                       "--service", SERVICE, "--stream", STREAM])
    assert code == 1
    err = capsys.readouterr().err
    assert err == "apply: OpenObserve not reachable at http://127.0.0.1:5080\n"


@pytest.mark.parametrize("url", ["ftp://127.0.0.1:5080", "http://user:pw@127.0.0.1:5080",
                                 "127.0.0.1:5080"])
def test_url_must_be_plain_http(tmp_path, capsys, url):
    oo = FakeOO()
    assert main(env_file(tmp_path), oo, "--url", url) == 2
    assert oo.calls == [] and "pw" not in capsys.readouterr().err


# --- fix round 1: the password rule, emails, plain-text logins, a lost user


SAFE = re.compile(r"[A-Za-z0-9_-]+")


def meets_the_rule(password):
    return (8 <= len(password) <= 128 and SAFE.fullmatch(password) is not None
            and re.search(r"[a-z]", password) and re.search(r"[A-Z]", password)
            and re.search(r"\d", password) and re.search(r"[-_]", password))


@pytest.mark.parametrize("password", [
    "alllowercase-1", "ALLUPPER-1", "NoDigits-here", "NoSpecial1abc", "Sh-1a", "x" * 125 + "Aa1-",
    "Has$dollar-1A", 'Has"quote-1A', "Has'quote-1A", "Has#hash-1A", "Has space-1A",
    "Has.dot-1A", "Has+plus-1A"])
def test_root_password_must_meet_the_rule(tmp_path, capsys, password):
    oo = FakeOO()
    assert main(env_file(tmp_path, ZO_ROOT_USER_PASSWORD=password), oo) == 2
    err = capsys.readouterr().err
    assert "ZO_ROOT_USER_PASSWORD" in err and password not in err
    assert oo.calls == []


def test_a_root_password_that_meets_the_rule_is_taken(tmp_path):
    assert meets_the_rule(ENV["ZO_ROOT_USER_PASSWORD"])
    assert main(env_file(tmp_path, ZO_ROOT_USER_PASSWORD="Aa1_" + "x" * 124), FakeOO()) == 0


def test_the_ingest_login_always_meets_the_rule():
    for _ in range(2000):
        assert meets_the_rule(apply.ingest_login())
    oo = FakeOO()
    apply_once(oo, saved=[])
    (posted,) = [c[2] for c in oo.calls if c[0] == "POST" and c[1] == "/api/default/users"]
    assert isinstance(posted, dict) and meets_the_rule(posted["password"])


def test_a_mixed_case_ingest_email_is_the_same_user():
    oo = FakeOO()
    saved: list[str] = []
    env = dict(ENV, OBSERVE_INGEST_USER="Ingest@Example.test")
    apply_once(oo, env, saved=saved)
    lines = apply_once(oo, dict(env, OBSERVE_INGEST_PASSWORD=saved[0]))
    assert "user ingest same" in lines
    assert list(oo.users) == [INGEST]


def test_the_email_is_quoted_in_the_delete_path():
    oo = FakeOO()
    email = "ingest+app@example.test"
    env = dict(ENV, OBSERVE_INGEST_USER=email)
    apply_once(oo, env, saved=[])
    apply_once(oo, env, saved=[])  # empty passcode: the user is made again
    assert oo.deleted == ["ingest%2Bapp@example.test"]
    assert ("DELETE", "/api/default/users/ingest%2Bapp@example.test") in [
        c[:2] for c in oo.calls]


@pytest.mark.parametrize("url, code", [
    ("http://127.0.0.1:5080", 0), ("http://localhost:5080", 0), ("http://[::1]:5080", 0),
    ("https://observe.example.test", 0), ("http://observe.example.test:5080", 2),
    ("http://[fd00::5]:5080", 2)])
def test_plain_http_only_to_this_host(tmp_path, capsys, url, code):
    oo = FakeOO()
    assert main(env_file(tmp_path), oo, "--url", url) == code
    if code:
        assert oo.calls == [] and "https://" in capsys.readouterr().err


def test_a_set_passcode_whose_user_is_gone_is_replaced_and_said(tmp_path, capsys):
    path = env_file(tmp_path, OBSERVE_INGEST_PASSWORD="old-made-up-passcode")
    oo = FakeOO()
    assert main(path, oo) == 0
    captured = capsys.readouterr()
    assert "user ingest created" in captured.out
    assert "replaced the old passcode" in captured.err
    assert "old-made-up-passcode" not in captured.err + captured.out
    assert f"OBSERVE_INGEST_PASSWORD={oo.passcodes[INGEST]}\n" in path.read_text()
    assert oo.deleted == []


def test_a_changed_dashboard_is_updated_with_its_hash():
    # v1.1.0 answers 500 to an update without the hash it gave.
    oo = FakeOO()
    saved: list[str] = []
    apply_once(oo, saved=saved)
    (dash_id,) = list(oo.dashboards)
    oo.dashboards[dash_id]["description"] = "changed by hand"
    lines = apply_once(oo, dict(ENV, OBSERVE_INGEST_PASSWORD=saved[0]))
    assert "dashboard demo updated" in lines
    put = [c for c in oo.calls if c[0] == "PUT" and "/dashboards/" in c[1]]
    assert len(put) == 1 and "?hash=" in put[0][1]
    assert oo.dashboards[dash_id]["description"] != "changed by hand"


def test_no_dashboards_folder_names_the_path(tmp_path, capsys):
    alerts = tmp_path / "alerts.yaml"
    alerts.write_text(ALERTS.read_text())
    path = env_file(tmp_path)
    code = apply.main(["--env", str(path), "--alerts", str(alerts), "--service", SERVICE,
                       "--stream", STREAM], client=lambda url, root: FakeOO())
    assert code == 0
    assert f"no dashboards found at {tmp_path / 'dashboards'}" in capsys.readouterr().err


def test_dashboards_found_says_nothing(tmp_path, capsys):
    assert main(env_file(tmp_path), FakeOO()) == 0
    assert "no dashboards found" not in capsys.readouterr().err
