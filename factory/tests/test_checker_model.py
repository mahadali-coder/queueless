"""#365: the address rule B of the checker model, its key file and its settings on a machine.
No test reaches a network: every host name is resolved by a stand-in."""
import http.server
import json
import os
import stat
import threading
import urllib.error
import urllib.request

import pytest

import checker_model as cm

KEY = "sk-checker-not-shown"


def resolving(*addresses):
    seen = []

    def resolve(host):
        seen.append(host)
        return list(addresses)
    resolve.seen = seen
    return resolve


def never(host):
    raise AssertionError(f"resolved {host}")


@pytest.mark.parametrize("url", ["https://api.example.com/v1", "https://8.8.8.8/v1",
                                 "https://models.example:8443"])
def test_https_to_any_address_is_fine(url):
    assert cm.address_problem(url, never) == (None, None)


@pytest.mark.parametrize("url", ["http://localhost:4000/v1", "http://127.0.0.1:4000",
                                 "http://[::1]:8000/v1", "http://LOCALHOST"])
def test_plain_http_to_this_machine_is_fine_with_no_warning(url):
    assert cm.address_problem(url, never) == (None, None)


@pytest.mark.parametrize("url", ["http://10.1.2.3:8000/v1", "http://172.20.0.1/v1",
                                 "http://192.168.1.5:4000", "http://[fd00::1]:8000/v1"])
def test_plain_http_to_a_private_address_is_fine_with_a_warning(url):
    problem, warning = cm.address_problem(url, never)
    assert problem is None
    assert warning == ("plain http:// to a private address: the key and the code cross the "
                       "network unencrypted")


@pytest.mark.parametrize("url", ["http://172.32.0.1/v1", "http://8.8.8.8/v1", "http://0.0.0.0",
                                 "http://169.254.169.254/v1", "http://[2001:db8::1]/v1",
                                 "http://[fe80::1]/v1", "ftp://10.1.2.3", "10.1.2.3:8000",
                                 "", "https://", "http://", "http://user:pw@127.0.0.1/v1",
                                 "http://127.0.0.1:port/v1"])
def test_any_other_address_is_refused_by_the_rule(url):
    problem, warning = cm.address_problem(url, never)
    assert problem == cm.URL_PROBLEM and warning is None
    assert "private address" in problem and "https://" in problem
    if len(url) > len("https://"):
        assert url not in problem


def test_a_host_name_is_judged_by_what_it_resolves_to():
    private = resolving("10.0.0.7")
    assert cm.address_problem("http://models.lan:8000/v1", private) == (None, cm.PRIVATE_WARNING)
    assert private.seen == ["models.lan"]
    assert cm.address_problem("http://box.lan", resolving("127.0.0.1")) == (None, None)
    mixed = resolving("10.0.0.7", "93.184.216.34")
    assert cm.address_problem("http://models.lan/v1", mixed) == (cm.URL_PROBLEM, None)
    mapped = resolving("::ffff:8.8.8.8")
    assert cm.address_problem("http://models.lan/v1", mapped) == (cm.URL_PROBLEM, None)


def test_a_host_name_that_does_not_resolve_is_refused():
    def fails(host):
        raise OSError("no such host")
    assert cm.address_problem("http://models.lan/v1", fails) == (cm.UNRESOLVED, None)
    assert cm.address_problem("http://models.lan/v1", resolving()) == (cm.UNRESOLVED, None)
    assert "models.lan" not in cm.UNRESOLVED


def env(url="https://models.example/v1", key=KEY):
    return {"CHECKER_MODEL_URL": url, "CHECKER_MODEL_NAME": "m", "CHECKER_MODEL_KEY": key}


def posting(monkeypatch):
    sent = []

    def post(url, headers, body, timeout):
        sent.append((url, headers, json.loads(body)))
        return json.dumps({"choices": [{"message": {"content": "answer"}}]})
    monkeypatch.setattr(cm, "_post", post)
    return sent


def test_a_host_that_resolves_to_a_public_address_later_is_refused_at_the_call(monkeypatch):
    sent = posting(monkeypatch)
    answers = [["10.0.0.7"], ["10.0.0.7"], ["93.184.216.34"]]
    call = cm.caller(env("http://models.lan:8000/v1"), resolve=lambda host: answers.pop(0))
    assert call("one") == "answer"
    with pytest.raises(cm.ModelError) as refused:
        call("two")
    assert str(refused.value) == cm.URL_PROBLEM and len(sent) == 1
    assert KEY not in str(refused.value) and "models.lan" not in str(refused.value)


def test_the_caller_uses_the_resolver_of_the_module_by_default(monkeypatch):
    posting(monkeypatch)
    monkeypatch.setattr(cm, "_resolve", resolving("8.8.8.8"))
    with pytest.raises(cm.ModelError, match="private address"):
        cm.caller(env("http://models.lan/v1"))


def test_the_key_is_optional_and_an_empty_key_sends_no_authorization(monkeypatch):
    sent = posting(monkeypatch)
    assert cm.missing({"CHECKER_MODEL_URL": "u", "CHECKER_MODEL_NAME": "m"}) == []
    assert cm.caller(env(key=""))("text") == "answer"
    url, headers, body = sent[0]
    assert "Authorization" not in headers and body["model"] == "m"
    cm.caller(env())("text")
    assert sent[1][1]["Authorization"] == "Bearer " + KEY


def test_missing_names_the_address_and_the_name_only():
    assert cm.missing({}) == ["CHECKER_MODEL_URL", "CHECKER_MODEL_NAME"]
    with pytest.raises(cm.ModelError, match="CHECKER_MODEL_NAME"):
        cm.caller({"CHECKER_MODEL_URL": "https://models.example/v1", "CHECKER_MODEL_KEY": KEY})


def test_a_key_that_cannot_be_sent_is_refused_without_showing_it():
    with pytest.raises(cm.ModelError) as refused:
        cm.caller(env(key="sk-one\ntwo"))
    assert "sk-one" not in str(refused.value)


def key_file(home):
    return home / ".config" / "factory" / "checker-key"


def test_a_written_key_has_mode_600_in_a_folder_700(tmp_path):
    path = cm.write_key(tmp_path, KEY)
    assert path == key_file(tmp_path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert cm.read_key(tmp_path) == KEY
    assert not list(path.parent.glob(".checker-key.new"))
    cm.write_key(tmp_path, "sk-second")
    assert cm.read_key(tmp_path) == "sk-second"


def test_write_key_tightens_a_folder_that_is_too_open(tmp_path):
    folder = tmp_path / ".config" / "factory"
    folder.mkdir(parents=True, mode=0o755)
    os.chmod(folder, 0o755)
    cm.write_key(tmp_path, KEY)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_no_key_file_is_no_key(tmp_path):
    assert cm.read_key(tmp_path) is None


def test_a_key_file_others_can_read_is_refused_and_never_read(tmp_path, monkeypatch):
    path = cm.write_key(tmp_path, KEY)
    os.chmod(path, 0o644)
    opened = []
    real_open = os.open
    monkeypatch.setattr(cm.os, "open", lambda *a, **k: opened.append(a) or real_open(*a, **k))
    with pytest.raises(cm.ModelError) as refused:
        cm.read_key(tmp_path)
    assert "chmod 600 ~/.config/factory/checker-key" in str(refused.value)
    assert KEY not in str(refused.value) and opened == []
    os.chmod(path, 0o600)
    os.chmod(path.parent, 0o750)
    with pytest.raises(cm.ModelError, match="chmod 600"):
        cm.read_key(tmp_path)


def test_a_key_file_that_is_a_link_is_refused(tmp_path):
    real = cm.write_key(tmp_path, KEY)
    target = tmp_path / "elsewhere"
    real.rename(target)
    real.symlink_to(target)
    with pytest.raises(cm.ModelError, match="link") as refused:
        cm.read_key(tmp_path)
    assert KEY not in str(refused.value)


def project(tmp_path, text=None):
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    if text is not None:
        (root / ".factory" / "local.env").write_text(text)
    return root


def test_machine_env_reads_local_env_and_the_key_file(tmp_path):
    root = project(tmp_path, "LOCAL_CODING_MODEL=x\nCHECKER_MODEL_URL=http://10.0.0.7:8000/v1\n"
                             "CHECKER_MODEL_NAME=checker\n")
    cm.write_key(tmp_path / "home", KEY)
    assert cm.machine_env(root, {}, tmp_path / "home") == {
        "CHECKER_MODEL_URL": "http://10.0.0.7:8000/v1", "CHECKER_MODEL_NAME": "checker",
        "CHECKER_MODEL_KEY": KEY}


def test_machine_env_takes_the_environment_first(tmp_path):
    root = project(tmp_path, "CHECKER_MODEL_URL=http://10.0.0.7/v1\nCHECKER_MODEL_NAME=local\n")
    cm.write_key(tmp_path / "home", KEY)
    environ = {"CHECKER_MODEL_NAME": "from-env", "CHECKER_MODEL_KEY": "sk-env"}
    assert cm.machine_env(root, environ, tmp_path / "home") == {
        "CHECKER_MODEL_URL": "http://10.0.0.7/v1", "CHECKER_MODEL_NAME": "from-env",
        "CHECKER_MODEL_KEY": "sk-env"}


def test_machine_env_with_no_file_and_no_key_is_empty(tmp_path):
    env = cm.machine_env(project(tmp_path), {}, tmp_path / "home")
    assert env == {name: "" for name in cm.ENV_NAMES}
    assert cm.missing(env) == ["CHECKER_MODEL_URL", "CHECKER_MODEL_NAME"]


def test_machine_env_honours_factory_local_env(tmp_path):
    other = tmp_path / "other.env"
    other.write_text("CHECKER_MODEL_URL=https://models.example/v1\nCHECKER_MODEL_NAME=n\n")
    env = cm.machine_env(project(tmp_path), {"FACTORY_LOCAL_ENV": str(other)}, tmp_path / "h")
    assert env["CHECKER_MODEL_URL"] == "https://models.example/v1"


def test_a_key_in_local_env_is_refused_without_showing_it(tmp_path):
    root = project(tmp_path, f"CHECKER_MODEL_KEY={KEY}\n")
    with pytest.raises(cm.ModelError) as refused:
        cm.machine_env(root, {}, tmp_path / "home")
    assert KEY not in str(refused.value) and "key" in str(refused.value)


def test_no_model_error_ever_holds_the_key(tmp_path, monkeypatch):
    posting(monkeypatch)
    texts = []
    for attempt in (lambda: cm.caller(env("http://8.8.8.8/v1")),
                    lambda: cm.caller({"CHECKER_MODEL_KEY": KEY}),
                    lambda: cm.caller(env(key=KEY + " x")),
                    lambda: cm.caller(env("http://models.lan/v1"), resolve=resolving("1.1.1.1")),
                    lambda: cm.write_key(tmp_path, KEY + "\x00")):
        with pytest.raises(cm.ModelError) as refused:
            attempt()
        texts.append(str(refused.value))
    path = cm.write_key(tmp_path, KEY)
    os.chmod(path, 0o640)
    with pytest.raises(cm.ModelError) as refused:
        cm.read_key(tmp_path)
    texts.append(str(refused.value))
    assert texts and not any(KEY in text for text in texts)


# Fix round 1: no proxy for plain http, the checked IP is the one connected to, and more.

def test_an_address_with_a_space_or_control_character_is_refused():
    for url in ("http://10.0.0.1\t.evil.com/v1", "http://10.0.0.1 .evil.com", "https://a\n.b",
                "http://10.0.0.1/v1\x00"):
        assert cm.address_problem(url, never) == (cm.URL_PROBLEM, None)
    with pytest.raises(cm.ModelError, match="private address"):
        cm.caller(env("http://10.0.0.1\t.evil.com/v1"), resolve=never)


def test_plain_http_connects_to_the_checked_ip_with_the_original_host(monkeypatch):
    sent = posting(monkeypatch)
    cm.caller(env("http://models.lan:8000/v1"), resolve=resolving("10.0.0.7", "10.0.0.8"))("x")
    url, headers, _ = sent[0]
    assert url == "http://10.0.0.7:8000/v1/chat/completions"
    assert headers["Host"] == "models.lan:8000"
    cm.caller(env("http://models.lan/v1"), resolve=resolving("fd00::5"))("x")
    url, headers, _ = sent[1]
    assert url == "http://[fd00::5]/v1/chat/completions" and headers["Host"] == "models.lan"


def test_https_and_ip_literals_are_not_rewritten(monkeypatch):
    sent = posting(monkeypatch)
    cm.caller(env("https://models.example/v1"), resolve=never)("x")
    cm.caller(env("http://10.0.0.7:8000/v1"), resolve=never)("x")
    cm.caller(env("http://localhost:4000/v1"), resolve=never)("x")
    assert [url for url, _, _ in sent] == ["https://models.example/v1/chat/completions",
                                          "http://10.0.0.7:8000/v1/chat/completions",
                                          "http://localhost:4000/v1/chat/completions"]
    assert not any("Host" in headers for _, headers, _ in sent)


def test_the_http_opener_ignores_proxy_settings_and_https_keeps_them(monkeypatch):
    monkeypatch.setenv("http_proxy", "http://10.255.255.1:9")
    monkeypatch.setenv("https_proxy", "http://10.255.255.1:9")
    plain = [h for h in cm._opener("http://10.0.0.7/v1").handlers
             if isinstance(h, urllib.request.ProxyHandler)]
    assert not any(h.proxies for h in plain)    # ProxyHandler({}) adds no handler
    secure = [h for h in cm._opener("https://models.example/v1").handlers
              if isinstance(h, urllib.request.ProxyHandler)]
    assert any(h.proxies.get("https") for h in secure)


class _Model(http.server.BaseHTTPRequestHandler):
    status = 200
    seen: list = []

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        type(self).seen.append({"path": self.path, "host": self.headers["Host"],
                                "auth": self.headers.get("Authorization"),
                                "body": json.loads(self.rfile.read(length))})
        answer = json.dumps({"choices": [{"message": {"content": "real answer"}}]}).encode()
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, format, *args):  # noqa: A002 - the base name
        pass


@pytest.fixture
def model_server():
    _Model.seen = []
    _Model.status = 200
    server = http.server.HTTPServer(("127.0.0.1", 0), _Model)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_the_real_opener_reaches_the_pinned_ip_past_a_proxy_setting(model_server, monkeypatch):
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", "http://10.255.255.1:9")
    monkeypatch.setenv("HTTP_PROXY", "http://10.255.255.1:9")
    url = f"http://checker.test:{model_server}/v1"
    call = cm.caller(env(url), resolve=resolving("127.0.0.1"))
    assert call("a prompt") == "real answer"
    seen = _Model.seen[0]
    assert seen["path"] == "/v1/chat/completions"
    assert seen["host"] == f"checker.test:{model_server}"
    assert seen["auth"] == "Bearer " + KEY and seen["body"]["model"] == "m"


def test_no_key_and_a_refusal_says_no_key_is_set(model_server):
    _Model.status = 401
    url = f"http://127.0.0.1:{model_server}/v1"
    with pytest.raises(cm.ModelError, match="no CHECKER_MODEL_KEY set"):
        cm.caller(env(url, key=""))("a prompt")
    assert _Model.seen[0]["auth"] is None
    with pytest.raises(urllib.error.HTTPError):
        cm.caller(env(url))("a prompt")


def test_read_key_checks_the_opened_file_again(tmp_path, monkeypatch):
    cm.write_key(tmp_path, KEY)
    real = os.fstat

    def widened(fd):
        info = real(fd)
        return os.stat_result((info.st_mode | 0o044,) + tuple(info)[1:])
    monkeypatch.setattr(cm.os, "fstat", widened)
    with pytest.raises(cm.ModelError, match="chmod 600") as refused:
        cm.read_key(tmp_path)
    assert KEY not in str(refused.value)


def test_write_key_syncs_before_it_replaces(tmp_path, monkeypatch):
    order = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(cm.os, "fsync", lambda fd: order.append("fsync") or real_fsync(fd))
    monkeypatch.setattr(cm.os, "replace",
                        lambda *a: order.append("replace") or real_replace(*a))
    cm.write_key(tmp_path, KEY)
    assert order == ["fsync", "replace"]


def test_machine_env_refuses_a_missing_file_factory_local_env_names(tmp_path):
    named = {"FACTORY_LOCAL_ENV": str(tmp_path / "secret-folder" / "gone.env")}
    with pytest.raises(cm.ModelError) as refused:
        cm.machine_env(project(tmp_path), named, tmp_path / "home")
    assert "FACTORY_LOCAL_ENV names is missing" in str(refused.value)
    assert "secret-folder" not in str(refused.value)


# --- #371: does a call leave this machine and its private network? ------------------------------

@pytest.mark.parametrize(("url", "addresses", "out"), [
    ("http://127.0.0.1:8000/v1", (), False),
    ("http://localhost:8000/v1", (), False),
    ("https://192.168.1.5/v1", (), False),
    ("http://[fd00::5]:8000/v1", (), False),
    ("https://203.0.113.5/v1", (), True),
    ("https://gpu.lan/v1", ("10.0.0.9",), False),
    ("https://api.example.com/v1", ("10.0.0.9", "203.0.113.5"), True),
])
def test_leaves_is_the_address_rule_kind_on_https_too(url, addresses, out):
    assert cm.leaves(url, resolving(*addresses) if addresses else never) is out


def test_a_host_that_does_not_resolve_may_leave():
    def unknown(host):
        raise OSError("no such host")
    assert cm.leaves("https://nowhere.example/v1", unknown) is True
    assert cm.leaves("not an address", never) is True


def test_machine_url_reads_the_environment_then_local_env(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory/local.env").write_text("CHECKER_MODEL_URL=http://127.0.0.1:9/v1\n")
    assert cm.machine_url(tmp_path, {}) == "http://127.0.0.1:9/v1"
    assert cm.machine_url(tmp_path, {"CHECKER_MODEL_URL": "https://x/v1"}) == "https://x/v1"
    assert cm.machine_url(tmp_path / "none", {}) == ""
