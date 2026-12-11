import email.message
import http.client
import io
import json
import urllib.request
import urllib.response

import pytest

import local_models
import local_questions

ADDRESS = "http://server.example:8000/v1"
FOUR = [ADDRESS, "coder-a", "fast-b", ""]
FILLED = ("LOCAL_BASE_URL=http://server.example:8000/v1\nLOCAL_CODING_MODEL=coder-a\n"
          "LOCAL_FAST_MODEL=fast-b\n")


class Terminal:
    """Gives the answers in turn. `EOFError` in the list is a terminal that was closed."""

    def __init__(self, *answers):
        self.answers, self.asked, self.lines = list(answers), [], []
        self.servers = []
        self.listed = ["coder-a", "fast-b"]

    def ask(self, question):
        self.asked.append(question)
        answer = self.answers.pop(0)
        if answer is EOFError:
            raise EOFError
        return answer

    def models(self, address, key):
        self.servers.append((address, key))
        return self.listed

    def ensure(self, root, key="qwen-code", interactive=True, environ=None):
        return local_questions.ensure(root, key, interactive=interactive, ask=self.ask,
                                      out=self.lines.append, models=self.models,
                                      environ=environ or {})

    @property
    def text(self):
        return "\n".join(self.lines)


def local_file(root, text=None):
    path = root / local_models.FILE
    if text is not None:
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return path


def test_with_no_file_the_four_values_are_asked_in_order_and_written(tmp_path):
    terminal = Terminal(*FOUR)
    outcome = terminal.ensure(tmp_path)
    assert outcome == local_questions.Outcome(ok=True, created=True)
    assert terminal.asked == [local_questions.QUESTIONS[name] for name in (
        "LOCAL_BASE_URL", "LOCAL_CODING_MODEL", "LOCAL_FAST_MODEL", "LOCAL_FAST_BASE_URL")]
    text = local_file(tmp_path).read_text(encoding="utf-8")
    assert text == local_questions.HEADER + FILLED + "LOCAL_FAST_BASE_URL=\n"
    assert local_models.load(tmp_path).base("fast") == ADDRESS
    assert terminal.lines[0] == local_questions.INTRO


def test_a_fast_model_can_have_its_own_address(tmp_path):
    terminal = Terminal(ADDRESS, "coder-a", "fast-b", "http://other.example:9000/v1")
    assert terminal.ensure(tmp_path).ok
    assert local_models.load(tmp_path).base("fast") == "http://other.example:9000/v1"
    assert terminal.servers == [(ADDRESS, ""), ("http://other.example:9000/v1", "")]


@pytest.mark.parametrize("key, name, answer", [
    ("claude-code-local", "GATEWAY_CLAUDE_SETTINGS", None),
    ("codex-local", "CODEX_PROFILE", "mine")])
def test_a_gateway_setup_is_asked_one_more_value(tmp_path, key, name, answer):
    theirs = tmp_path / "gateway settings.json"
    theirs.write_text("{not even json: the file is never opened", encoding="utf-8")
    answer = answer or str(theirs)
    terminal = Terminal(*FOUR, answer)
    assert terminal.ensure(tmp_path, key).ok
    assert terminal.asked[-1] == local_questions.QUESTIONS[name] and len(terminal.asked) == 5
    assert local_models.parse(local_file(tmp_path).read_text(encoding="utf-8"))[name] == answer


def test_no_question_asks_for_a_key_and_none_is_written(tmp_path):
    assert all("key" not in question.lower() for question in local_questions.QUESTIONS.values())
    terminal = Terminal(*FOUR)
    terminal.ensure(tmp_path, environ={"LOCAL_API_KEY": "sk-secret-value"})
    assert terminal.servers == [(ADDRESS, "sk-secret-value")]      # sent to that server only
    assert "sk-secret-value" not in local_file(tmp_path).read_text(encoding="utf-8")
    assert "sk-secret-value" not in terminal.text
    assert "do not type one" in local_questions.INTRO


@pytest.mark.parametrize("bad", ["https://someone:hunter2@server.example/v1",
                                 "https://hunter2@server.example/v1", "http://[broken/v1", ""])
def test_an_address_that_breaks_the_rules_is_refused_and_asked_again(tmp_path, bad):
    terminal = Terminal(bad, *FOUR)
    assert terminal.ensure(tmp_path).ok
    assert terminal.asked[:2] == [local_questions.QUESTIONS["LOCAL_BASE_URL"]] * 2
    assert "LOCAL_BASE_URL" in terminal.lines[1]
    assert "hunter2" not in terminal.text and "someone" not in terminal.text
    assert local_models.load(tmp_path).base_url == ADDRESS


def test_an_empty_model_name_is_asked_again(tmp_path):
    terminal = Terminal(ADDRESS, "  ", "coder-a", "fast-b", "")
    assert terminal.ensure(tmp_path).ok
    assert "LOCAL_CODING_MODEL may not be empty." in terminal.lines


@pytest.mark.parametrize("answer, said", [
    ("gateway.json", "must be a full path"), ("/no/such/folder/gateway.json", "no file at")])
def test_the_gateway_file_must_be_a_full_path_to_a_file_that_exists(tmp_path, answer, said):
    theirs = tmp_path / "gateway.json"
    theirs.write_text("{}", encoding="utf-8")
    terminal = Terminal(*FOUR, answer, str(theirs))
    assert terminal.ensure(tmp_path, "claude-code-local").ok
    assert said in terminal.text and "/no/such/folder" not in terminal.text


def test_a_path_that_starts_in_the_home_folder_is_written_in_full(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "gateway.json").write_text("{}", encoding="utf-8")
    terminal = Terminal(*FOUR, "~/gateway.json")
    assert terminal.ensure(tmp_path / "repo", "claude-code-local").ok
    assert local_models.load(tmp_path / "repo").gateway_claude_settings == str(
        tmp_path / "gateway.json")


def test_a_terminal_closed_in_the_middle_leaves_no_file_and_no_draft(tmp_path):
    terminal = Terminal(ADDRESS, "coder-a", EOFError)
    outcome = terminal.ensure(tmp_path)
    assert not outcome.ok and not outcome.created and "./install.sh --setup qwen-code" in (
        outcome.todo)
    assert not (tmp_path / ".factory").exists() and terminal.servers == []
    assert f"Nothing was written to {local_models.FILE}." in terminal.lines


def test_an_answer_refused_every_time_gives_up(tmp_path):
    terminal = Terminal(*[""] * local_questions.TRIES)
    assert not terminal.ensure(tmp_path).ok
    assert len(terminal.asked) == local_questions.TRIES and not local_file(tmp_path).exists()


def test_without_a_terminal_nothing_is_asked_and_the_example_is_named(tmp_path):
    terminal = Terminal()
    outcome = terminal.ensure(tmp_path, interactive=False)
    assert not outcome.ok and terminal.asked == [] and terminal.lines == []
    assert local_models.EXAMPLE in outcome.todo and "no terminal" in outcome.todo


def test_a_file_that_is_there_is_used_as_it_is_and_nothing_is_asked(tmp_path):
    mine = "# my notes\n\n" + FILLED + "LOCAL_CONTEXT_TOKENS=4096\n"
    path = local_file(tmp_path, mine)
    before = path.stat().st_mtime_ns
    terminal = Terminal()
    assert terminal.ensure(tmp_path, interactive=False) == local_questions.Outcome(ok=True)
    assert path.read_text(encoding="utf-8") == mine and path.stat().st_mtime_ns == before
    assert terminal.asked == [] and terminal.servers == [] and terminal.lines == []


def test_a_file_with_an_empty_needed_value_is_asked_that_value_only(tmp_path):
    mine = "# my notes\n" + FILLED.replace("fast-b", "") + "CODEX_PROFILE=\n# the end\n"
    path = local_file(tmp_path, mine)
    terminal = Terminal("fast-b", "mine")
    outcome = terminal.ensure(tmp_path, "codex-local")
    assert outcome.ok and not outcome.created       # the person made the file: not recorded
    assert terminal.asked == [local_questions.QUESTIONS["LOCAL_FAST_MODEL"],
                              local_questions.QUESTIONS["CODEX_PROFILE"]]
    assert path.read_text(encoding="utf-8") == (
        "# my notes\n" + FILLED + "CODEX_PROFILE=mine\n# the end\n")


def test_a_needed_name_the_file_does_not_have_is_added_at_the_end(tmp_path):
    path = local_file(tmp_path, FILLED.rstrip("\n"))        # no line end, no CODEX_PROFILE
    assert Terminal("mine").ensure(tmp_path, "codex-local").ok
    assert path.read_text(encoding="utf-8") == FILLED + "CODEX_PROFILE=mine\n"


def test_with_value_changes_the_last_line_that_sets_the_name():
    text = "A=1\n# A=old\nA=\nB=2\n"
    assert local_questions.with_value(text, "A", "x") == "A=1\n# A=old\nA=x\nB=2\n"
    assert local_questions.with_value("", "A", "x") == "A=x\n"


@pytest.mark.parametrize("text", [FILLED + "LOCAL_API_KEY=sk-secret-value\n",
                                  FILLED + "a pasted line\n", FILLED + "NO_SUCH_NAME=1\n",
                                  FILLED + "LOCAL_CONTEXT_TOKENS=many\n"])
def test_a_file_with_a_mistake_stops_the_step_and_is_not_rewritten(tmp_path, text):
    path = local_file(tmp_path, text)
    terminal = Terminal()
    outcome = terminal.ensure(tmp_path)
    assert not outcome.ok and outcome.todo.startswith(f"Correct {local_models.FILE}")
    assert path.read_text(encoding="utf-8") == text and terminal.asked == []
    assert "sk-secret-value" not in terminal.text and local_models.FILE in terminal.text


def test_a_file_that_is_not_text_stops_the_step(tmp_path):
    local_file(tmp_path, "").write_bytes(b"\xff\xfe\x00")
    terminal = Terminal()
    assert not terminal.ensure(tmp_path).ok
    assert terminal.lines == [f"{local_models.FILE} cannot be read."]


def test_a_server_that_gives_no_answer_is_a_warning_that_names_the_setting(tmp_path):
    terminal = Terminal(*FOUR)
    terminal.listed = None
    outcome = terminal.ensure(tmp_path)
    assert outcome.ok and len(outcome.warnings) == 1
    assert outcome.warnings[0].startswith("LOCAL_BASE_URL: the server gave no list of models.")
    assert "server.example" not in terminal.text
    assert terminal.lines[-1] == "warning   " + outcome.warnings[0]


def test_a_model_the_server_does_not_list_is_a_warning_that_names_the_setting(tmp_path):
    terminal = Terminal(ADDRESS, "coder-a", "fast-b", "http://other.example:9000/v1")
    terminal.listed = ["coder-a"]
    outcome = terminal.ensure(tmp_path)
    assert outcome.ok and outcome.warnings == (
        "LOCAL_FAST_MODEL is not in the list of models of the server (LOCAL_FAST_BASE_URL).",)
    assert "fast-b" not in " ".join(outcome.warnings)


class Opener:
    """Stands in for the opener of local_questions: `open` is the function given."""

    def __init__(self, function):
        self.open = function


class Answer:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def read(self, *size):
        return self.body


def test_list_models_reads_the_names_and_sends_the_key_as_a_header(monkeypatch):
    seen = {}

    def urlopen(request, timeout):
        seen.update(url=request.full_url, key=request.get_header("Authorization"),
                    timeout=timeout)
        return Answer(json.dumps({"data": [{"id": "coder-a"}, {"id": "fast-b"}, {}]}).encode())

    monkeypatch.setattr(local_questions, "OPENER", Opener(urlopen))
    assert local_questions.list_models(ADDRESS + "/", "k") == ["coder-a", "fast-b"]
    assert seen == {"url": ADDRESS + "/models", "key": "Bearer k",
                    "timeout": local_questions.TIME_LIMIT}
    local_questions.list_models(ADDRESS, "")
    assert seen["key"] is None


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"data": 7}', OSError("down"),
                                  TimeoutError(), http.client.BadStatusLine("x"),
                                  http.client.IncompleteRead(b"")])
def test_list_models_gives_none_for_anything_but_a_list_of_models(monkeypatch, body):
    def urlopen(request, timeout):
        if isinstance(body, Exception):
            raise body
        return Answer(body)

    monkeypatch.setattr(local_questions, "OPENER", Opener(urlopen))
    assert local_questions.list_models(ADDRESS, "") is None


def test_list_models_asks_only_a_web_address(monkeypatch):
    def urlopen(request, timeout):
        raise AssertionError("opened something that is not a web address")

    monkeypatch.setattr(local_questions, "OPENER", Opener(urlopen))
    assert local_questions.list_models("file:///etc/hostname", "") is None


def test_an_address_with_a_space_in_the_host_gives_no_answer_and_does_not_crash():
    # Nothing is stubbed and no connection is made: the address is refused before it is opened.
    assert local_questions.list_models("http://my server:8000/v1", "k") is None


class Redirecting(urllib.request.HTTPHandler):
    """An http server that answers every request with a redirect to another host."""

    def __init__(self):
        self.requests = []

    def http_open(self, request):
        self.requests.append((request.full_url, request.get_header("Authorization")))
        headers = email.message.Message()
        headers["Location"] = "http://elsewhere.example/models"
        response = urllib.response.addinfourl(io.BytesIO(b""), headers, request.full_url, 302)
        response.msg = "Found"
        return response


def test_the_key_is_never_sent_on_after_a_redirect(monkeypatch):
    server = Redirecting()
    opener = urllib.request.build_opener(local_questions.NoRedirect, server)
    monkeypatch.setattr(local_questions, "OPENER", opener)
    assert local_questions.list_models(ADDRESS, "k") is None
    assert server.requests == [(ADDRESS + "/models", "Bearer k")]      # one request, one host
    local = local_models.read(FILLED)
    warnings = local_questions.server_warnings(
        local, local_questions.list_models, {"LOCAL_API_KEY": "k"})
    assert warnings and warnings[0].startswith("LOCAL_BASE_URL: the server gave no list")
    assert all("elsewhere" not in url for url, _ in server.requests)


def test_a_draft_is_not_left_behind_when_the_write_fails(tmp_path, monkeypatch):
    def broken(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(local_questions.os, "replace", broken)
    path = tmp_path / ".factory" / "local.env"
    with pytest.raises(OSError):
        local_questions._write(path, "A=1\n")
    assert list(path.parent.iterdir()) == []


@pytest.mark.parametrize("bad", ["localhost:8000/v1", "someone:hunter2@server.example/v1"])
def test_an_answer_without_http_in_front_is_refused_and_asked_again(tmp_path, bad):
    terminal = Terminal(bad, *FOUR)
    assert terminal.ensure(tmp_path).ok
    assert "LOCAL_BASE_URL must start with http:// or https://" in terminal.lines[1]
    assert "hunter2" not in terminal.text


# --- found on a fresh machine (P2-S32): the words around the questions ---------------------

def test_the_words_before_the_questions_say_what_the_two_models_are():
    intro = local_questions.INTRO
    assert "one that writes code" in intro and "a fast one" in intro
    assert "One model can do both" in intro


def test_the_words_before_the_questions_say_what_to_do_when_the_server_wants_a_key():
    intro = local_questions.INTRO
    assert "do not type one" in intro
    assert f"export {local_models.KEY_VARIABLE}=" in intro


def test_no_question_takes_one_address_for_all_models_as_given():
    questions = local_questions.QUESTIONS
    assert "for the coding model" in questions["LOCAL_BASE_URL"]
    assert "the same name again" in questions["LOCAL_FAST_MODEL"]
    assert "Enter: the same address" in questions[local_questions.FAST_ADDRESS]
    assert not any("same server" in question or "on that server" in question
                   for question in questions.values())


def test_one_model_named_twice_with_its_address_twice_is_taken(tmp_path):
    terminal = Terminal(ADDRESS, "coder-a", "coder-a", ADDRESS)
    assert terminal.ensure(tmp_path).ok
    local = local_models.load(tmp_path)
    assert local.model("coding") == local.model("fast") == "coder-a"
    assert local.base("coding") == local.base("fast") == ADDRESS


# --- found by the final review (P2-S33): the draft of the local file -----------------------

def test_a_link_planted_at_the_old_draft_name_does_not_get_what_was_typed(tmp_path):
    (tmp_path / ".factory").mkdir()
    other = tmp_path / "notes.md"
    other.write_text("mine\n")
    (tmp_path / ".factory" / "local.env.new").symlink_to(other)
    assert Terminal(*FOUR).ensure(tmp_path).ok
    assert other.read_text() == "mine\n"
    path = local_file(tmp_path)
    assert path.is_file() and not path.is_symlink() and "coder-a" in path.read_text()


# --- parked by the final review of plan 2i, closed in the clean-up (P2-S34) ----------------

def test_the_key_does_not_go_through_a_proxy_of_the_shell(monkeypatch):
    import importlib
    monkeypatch.setenv("http_proxy", "http://proxy.example:3128")
    monkeypatch.setenv("https_proxy", "http://proxy.example:3128")
    try:
        made = importlib.reload(local_questions)
        assert not any(getattr(handler, "proxies", None) for handler in made.OPENER.handlers)
    finally:
        monkeypatch.undo()
        importlib.reload(local_questions)
