"""`deploy/observe/query.py`: counts only, from the reader file only. A fake OpenObserve stands
in; nothing reaches a server and no port is bound. Every value is made up."""
import builtins
import importlib.util
import io
import re
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
OBSERVE = ROOT / "deploy" / "observe"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


query = load("observe_query", OBSERVE / "query.py")

USER = "reader@example.test"
PASSWORD = "reader-pass-made-up-222"


class FakeOO:
    def __init__(self, users_status=401, counts=None):
        self.users_status = users_status
        self.counts = counts or {("app", "traces"): 12, ("app", "logs"): 3,
                                 ("app_requests", "metrics"): 1, ("bad name", "logs"): 9}
        self.calls: list[tuple[str, str, object]] = []

    def call(self, method, path, body: Any = None) -> tuple[int, Any]:
        self.calls.append((method, path, body))
        path, _, query_text = path.partition("?")
        kind = query_text.removeprefix("type=")
        if method == "GET" and path == "/api/default/users":
            return self.users_status, {"data": []} if self.users_status == 200 else "denied"
        if method == "GET" and path == "/api/default/streams":
            return 200, {"list": [{"name": n} for (n, t) in self.counts if t == kind]}
        if method == "POST" and path == "/api/default/_search":
            found = re.search(r'FROM "([^"]+)"', body["query"]["sql"])
            assert found
            stream = found.group(1)
            hits = self.counts[(stream, kind)]
            if "match_all" in body["query"]["sql"]:
                hits = 0
            return 200, {"hits": [{"c": hits}], "total": 1}
        raise AssertionError(f"unexpected call {method} {path}")


@pytest.fixture
def cred(tmp_path):
    path = tmp_path / "reader.env"
    path.write_text(f"# a comment\nOBSERVE_READER_USER={USER}\n"
                    f"OBSERVE_READER_PASSWORD={PASSWORD}\n")
    return path


def run(args, oo, cred):
    seen = []

    def client(url, user, password):
        seen.append((url, user, password))
        return oo

    code = query.main([*args, "--cred", str(cred)], client=client)
    return code, seen


def test_never_opens_observe_env(cred, monkeypatch):
    opened = []
    real_open = builtins.open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    oo = FakeOO()
    code, seen = run(["rows_last_hour"], oo, cred)
    assert code == 0
    assert opened == [str(cred)]
    assert seen == [("http://127.0.0.1:5080", USER, PASSWORD)]
    with pytest.raises(SystemExit):
        query.main(["rows_last_hour", "--env", str(cred)], client=lambda *a: oo)


def test_refuses_a_credential_that_can_list_users(cred, capsys):
    oo = FakeOO(users_status=200)
    code, _ = run(["rows_last_hour"], oo, cred)
    assert code == 2
    assert [c[:2] for c in oo.calls] == [("GET", "/api/default/users")]
    captured = capsys.readouterr()
    assert captured.out == "" and "refused" in captured.err


def test_output_is_counts_only(cred, capsys):
    code, _ = run(["rows_last_hour"], FakeOO(), cred)
    assert code == 0
    out = capsys.readouterr().out
    assert out.splitlines() == ["app/logs 3", "app/traces 12", "app_requests/metrics 1"]
    code, _ = run(["marker", "zz-mark-20261025T1200Z"], FakeOO(), cred)
    assert code == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines and all(re.fullmatch(r"[\w.-]+/(logs|traces|metrics) \d+", x) for x in lines)
    assert all(line.endswith(" 0") for line in lines)
    assert PASSWORD not in out and USER not in out


@pytest.mark.parametrize("args", [["everything"], ["marker"], ["marker", "x' OR '1'='1"],
                                  ["rows_last_hour", "extra"]])
def test_only_named_searches(cred, args):
    oo = FakeOO()
    code, seen = run(args, oo, cred)
    assert code == 2
    assert oo.calls == [] and seen == []


def test_only_search_calls(cred):
    for args in (["rows_last_hour"], ["marker", "zz-mark-1"], ["summary_7d"]):
        oo = FakeOO()
        assert run(args, oo, cred)[0] == 0
        assert oo.calls[0][:2] == ("GET", "/api/default/users")
        for method, path, _ in oo.calls[1:]:
            assert (method, path.partition("?")[0]) in {("GET", "/api/default/streams"),
                                                         ("POST", "/api/default/_search")}
    assert set(query.SEARCHES) == {"rows_last_hour", "marker", "summary_7d"}


def test_counts_by_stream():
    assert query.count(FakeOO(), "summary_7d", None) == {
        "app/logs": 3, "app/traces": 12, "app_requests/metrics": 1}


def test_a_failed_search_is_one_line(cred, capsys):
    class Broken(FakeOO):
        def call(self, method, path, body: Any = None) -> tuple[int, Any]:
            if method == "POST":
                return 500, None
            return super().call(method, path, body)

    class NoList(FakeOO):
        def call(self, method, path, body: Any = None) -> tuple[int, Any]:
            if path.startswith("/api/default/streams"):
                return 503, None
            return super().call(method, path, body)

    assert run(["rows_last_hour"], Broken(), cred)[0] == 1
    assert "could not be searched (500)" in capsys.readouterr().err
    assert run(["rows_last_hour"], NoList(), cred)[0] == 1
    assert "could not be listed (503)" in capsys.readouterr().err


class Answer(io.BytesIO):
    def __init__(self, status, raw):
        super().__init__(raw)
        self.status = status


def test_http_client_sends_basic_auth_and_reads_answers():
    client = query.HttpClient("http://127.0.0.1:5080/", USER, PASSWORD)
    seen = []

    def opener(request, timeout):
        seen.append((request.full_url, request.headers["Authorization"], request.data))
        return Answer(200, b'{"hits": []}')

    client.open = opener
    assert client.call("POST", "/api/x", {"a": 1}) == (200, {"hits": []})
    assert seen[0][0] == "http://127.0.0.1:5080/api/x" and seen[0][1].startswith("Basic ")
    assert PASSWORD not in seen[0][1]

    def http_error(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "no", Message(), None)

    client.open = http_error
    assert client.call("GET", "/x") == (401, None)
    client.open = lambda request, timeout: Answer(200, b"<html>")
    assert client.call("GET", "/x") == (200, None)


@pytest.mark.parametrize("error", [urllib.error.URLError("refused"), ConnectionRefusedError(),
                                   TimeoutError()])
def test_openobserve_not_reachable_is_one_line(cred, capsys, error):
    def make(url, user, password):
        client = query.HttpClient(url, user, password)

        def opener(request, timeout):
            raise error

        client.open = opener
        return client

    code = query.main(["rows_last_hour", "--cred", str(cred)], client=make)
    assert code == 1
    assert capsys.readouterr().err == "query: OpenObserve not reachable at http://127.0.0.1:5080\n"


def test_reader_example_points_at_the_web_page():
    text = (OBSERVE / "reader.env.example").read_text()
    assert "web page" in text and "README.md" in text


@pytest.mark.parametrize("url", ["ftp://127.0.0.1:5080", "http://user:pw@127.0.0.1:5080"])
def test_url_must_be_plain_http(cred, capsys, url):
    oo = FakeOO()
    code, seen = run(["rows_last_hour", "--url", url], oo, cred)
    assert code == 2 and seen == [] and "pw" not in capsys.readouterr().err


@pytest.mark.parametrize("url, code", [
    ("http://localhost:5080", 0), ("http://[::1]:5080", 0), ("https://observe.example.test", 0),
    ("http://observe.example.test:5080", 2)])
def test_plain_http_only_to_this_host(cred, url, code):
    oo = FakeOO()
    assert run(["rows_last_hour", "--url", url], oo, cred)[0] == code
    assert (oo.calls == []) == bool(code)
