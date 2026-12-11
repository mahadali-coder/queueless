from pathlib import Path

import pytest

import local_models

GOOD = """# the machine's own facts
LOCAL_BASE_URL=http://localhost:8000/v1

LOCAL_CODING_MODEL=coder-a
LOCAL_FAST_MODEL=fast-b
"""


def write(root, text):
    (root / ".factory").mkdir(exist_ok=True)
    (root / local_models.FILE).write_text(text, encoding="utf-8")


def test_reads_the_three_required_values(tmp_path):
    write(tmp_path, GOOD)
    local = local_models.load(tmp_path)
    assert (local.base_url, local.coding, local.fast) == (
        "http://localhost:8000/v1", "coder-a", "fast-b")
    assert local.context_tokens is None and local.extra_body == {}
    assert local.gateway_claude_settings == "" and local.codex_profile == ""
    assert local.base("coding") == local.base("fast") == "http://localhost:8000/v1"


def test_comments_and_blank_lines_are_skipped():
    assert local_models.parse("# a\n\n  \nA=1\n") == {"A": "1"}


def test_a_value_may_hold_an_equals_sign():
    assert local_models.parse("LOCAL_BASE_URL=http://h/v1?a=b\n") == {
        "LOCAL_BASE_URL": "http://h/v1?a=b"}


def test_a_missing_file_names_the_example(tmp_path):
    with pytest.raises(local_models.LocalError, match="local.env.example"):
        local_models.load(tmp_path)


def test_a_missing_required_value_is_named(tmp_path):
    write(tmp_path, "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=coder-a\n")
    with pytest.raises(local_models.LocalError, match="LOCAL_FAST_MODEL"):
        local_models.load(tmp_path)


@pytest.mark.parametrize("name", ["LOCAL_API_KEY", "GATEWAY_TOKEN", "MY_SECRET", "DB_PASSWORD"])
def test_a_key_does_not_belong_in_the_file(tmp_path, name):
    write(tmp_path, GOOD + f"{name}=value-that-must-not-be-shown\n")
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    # By its number only: the part before `=` can be a pasted key that ends in such a word.
    assert "line 6" in str(error.value) and name not in str(error.value)
    assert "value-that-must-not-be-shown" not in str(error.value)


def test_an_unknown_name_is_refused_by_its_line_only(tmp_path):
    write(tmp_path, GOOD + "LOCAL_CODNG_MODEL=typo\n")
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    text = str(error.value)
    assert "line 6" in text and "unknown name" in text and local_models.EXAMPLE in text
    assert "LOCAL_CODNG_MODEL" not in text and "typo" not in text


@pytest.mark.parametrize("pasted", ["sk-live-0123456789abcdefABCDEF==", "c2VjcmV0X3ZhbHVlXzEyMw==",
                                    "JBSWY3DPEHPK3PXP====", "plainwordwithoutanymark"])
def test_a_pasted_key_on_its_own_line_is_never_shown(tmp_path, pasted):
    write(tmp_path, GOOD + pasted + "\n")
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    text = str(error.value)
    assert "line 6" in text and pasted.rstrip("=") not in text


@pytest.mark.parametrize("name", ["LOCAL_BASE_URL", "LOCAL_FAST_BASE_URL"])
@pytest.mark.parametrize("address", ["https://someone:hunter2-secret@host.example/v1",
                                     "https://hunter2-secret@host.example/v1",
                                     "https://:hunter2-secret@host.example/v1"])
def test_an_address_with_a_user_or_a_password_is_refused(tmp_path, name, address):
    lines = GOOD if name == "LOCAL_FAST_BASE_URL" else GOOD.replace(
        "LOCAL_BASE_URL=http://localhost:8000/v1", "")
    write(tmp_path, lines + f"{name}={address}\n")
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    text = str(error.value)
    assert name in text and "LOCAL_API_KEY" in text
    assert "hunter2" not in text and "someone" not in text and "host.example" not in text


def test_an_address_that_cannot_be_read_is_refused_without_its_value(tmp_path):
    write(tmp_path, GOOD.replace("http://localhost:8000/v1", "http://[not-an-address/v1"))
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    assert "LOCAL_BASE_URL" in str(error.value) and "not-an-address" not in str(error.value)


def test_a_plain_address_with_a_port_and_a_query_still_loads(tmp_path):
    write(tmp_path, GOOD.replace("http://localhost:8000/v1", "http://h.example:8000/v1?a=b@c"))
    assert local_models.load(tmp_path).base_url == "http://h.example:8000/v1?a=b@c"


@pytest.mark.parametrize("value", ["[1]", "{bad"])
def test_extra_body_must_be_a_json_object(tmp_path, value):
    write(tmp_path, GOOD + f"LOCAL_EXTRA_BODY={value}\n")
    with pytest.raises(local_models.LocalError, match="LOCAL_EXTRA_BODY"):
        local_models.load(tmp_path)


def test_context_must_be_a_whole_number(tmp_path):
    write(tmp_path, GOOD + "LOCAL_CONTEXT_TOKENS=many\n")
    with pytest.raises(local_models.LocalError, match="LOCAL_CONTEXT_TOKENS"):
        local_models.load(tmp_path)


def test_model_by_role(tmp_path):
    write(tmp_path, GOOD + 'LOCAL_EXTRA_BODY={"a": {"b": false}}\n'
          "LOCAL_FAST_BASE_URL=http://localhost:9000/v1\n")
    local = local_models.load(tmp_path)
    assert local.model("coding") == "coder-a" and local.model("fast") == "fast-b"
    assert local.base("coding") == "http://localhost:8000/v1"
    assert local.base("fast") == "http://localhost:9000/v1"
    assert local.extra_body == {"a": {"b": False}}
    with pytest.raises(local_models.LocalError, match="role"):
        local.model("big")


def test_the_example_file_loads():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    values = local_models.parse((root / local_models.EXAMPLE).read_text(encoding="utf-8"))
    assert set(local_models.REQUIRED) <= set(values)
    assert all(".example/" in values[name] or "your-" in values[name]
               for name in local_models.REQUIRED)
    local_models.read((root / local_models.EXAMPLE).read_text(encoding="utf-8"))


def test_read_takes_the_text_and_follows_the_rules_of_load(tmp_path):
    assert local_models.read(GOOD).coding == "coder-a"
    write(tmp_path, GOOD)
    assert local_models.read(GOOD) == local_models.load(tmp_path)
    with pytest.raises(local_models.LocalError, match="LOCAL_FAST_MODEL"):
        local_models.read("LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=a\n")


def test_address_problem_gives_a_sentence_without_the_address():
    assert local_models.address_problem("LOCAL_BASE_URL", "http://localhost:8000/v1") is None
    assert local_models.address_problem("LOCAL_FAST_BASE_URL", "") is None
    found = local_models.address_problem("LOCAL_BASE_URL", "https://someone:hunter2@h.example/")
    assert found is not None and "LOCAL_BASE_URL holds a user or a password" in found
    assert "hunter2" not in found and "h.example" not in found
    assert local_models.address_problem("LOCAL_BASE_URL", "http://[broken/v1") == (
        "LOCAL_BASE_URL is not an address that can be read.")


@pytest.mark.parametrize("address", [
    "someone:hunter2@host.example/v1", "http:/someone:hunter2@host.example/v1",
    "host.example:8000/v1", "localhost:8000/v1", "//host.example/v1", "ftp://host.example/v1",
    "file:///etc/hostname", "http://", "https:///v1", "http://:8000/v1"])
def test_an_address_must_start_with_http_or_https_and_name_a_host(tmp_path, address):
    write(tmp_path, GOOD.replace("http://localhost:8000/v1", address))
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    text = str(error.value)
    assert "LOCAL_BASE_URL must start with http:// or https:// and name a host." in text
    assert "hunter2" not in text and "someone" not in text and "host.example" not in text


@pytest.mark.parametrize("address", [
    "http://localhost:8000/v1", "HTTPS://Host.Example/v1", "http://[::1]:8000/v1",
    "http://203.0.113.5/v1", "https://host.example/v1?a=b@c#d@e"])
def test_a_plain_web_address_is_taken(tmp_path, address):
    write(tmp_path, GOOD.replace("http://localhost:8000/v1", address))
    assert local_models.load(tmp_path).base_url == address


def test_a_pasted_key_that_ends_like_a_secret_name_is_shown_by_its_line_only(tmp_path):
    write(tmp_path, GOOD + "sk_live_0123456789abcdef_KEY=more-of-the-key\n")
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    text = str(error.value)
    assert "line 6" in text and "sk_live" not in text and "more-of-the-key" not in text


def test_a_local_model_is_of_the_family_local_until_the_team_names_one(tmp_path):
    write(tmp_path, GOOD)
    local = local_models.load(tmp_path)
    assert local.family_of("coding") == local.family_of("fast") == local_models.FAMILY == "local"


def test_the_team_can_name_the_family_of_each_local_model(tmp_path):
    write(tmp_path, GOOD + "LOCAL_FAMILY=family-a\n")
    local = local_models.load(tmp_path)
    assert local.family_of("coding") == local.family_of("fast") == "family-a"   # one for both
    write(tmp_path, GOOD + "LOCAL_FAMILY=family-a\nLOCAL_FAST_FAMILY=family-b\n")
    local = local_models.load(tmp_path)
    assert (local.family_of("coding"), local.family_of("fast")) == ("family-a", "family-b")
    write(tmp_path, GOOD + "LOCAL_FAST_FAMILY=family-b\n")
    local = local_models.load(tmp_path)
    assert (local.family_of("coding"), local.family_of("fast")) == ("local", "family-b")
    with pytest.raises(local_models.LocalError, match="unknown model role"):
        local.family_of("slow")


@pytest.mark.parametrize("name", ["LOCAL_FAMILY", "LOCAL_FAST_FAMILY"])
@pytest.mark.parametrize("bad", ["two words", "http://marker-host.example/v1", "a" * 41, "-a"])
def test_a_family_name_is_one_plain_word_and_a_wrong_one_is_never_shown(tmp_path, name, bad):
    write(tmp_path, GOOD + f"{name}={bad}\n")
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    assert name in str(error.value) and "one word" in str(error.value)
    assert bad not in str(error.value)


def test_the_example_file_names_the_two_family_values_and_says_what_they_are_not():
    text = (Path(__file__).resolve().parents[2] / local_models.EXAMPLE).read_text(encoding="utf-8")
    assert "\nLOCAL_FAMILY=\n" in text and "\nLOCAL_FAST_FAMILY=\n" in text
    assert "not the name of a model" in text
    assert local_models.read(text).family_of("fast") == "local"     # the example still loads


# --- FACTORY_LOCAL_ENV: the file of another folder (worktrees, CI runners) ----------------------

def test_local_env_from_factory_local_env(tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere" / "local.env"
    elsewhere.parent.mkdir()
    elsewhere.write_text(GOOD, encoding="utf-8")
    root = tmp_path / "worktree"
    root.mkdir()
    monkeypatch.setenv("FACTORY_LOCAL_ENV", str(elsewhere))
    assert local_models.load(root).coding == "coder-a"
    assert local_models.path_of(root) == elsewhere
    write(root, GOOD.replace("coder-a", "coder-z"))         # the variable wins over the file
    assert local_models.load(root).coding == "coder-a"
    monkeypatch.delenv("FACTORY_LOCAL_ENV")
    assert local_models.load(root).coding == "coder-z"
    assert local_models.load(root, {"FACTORY_LOCAL_ENV": str(elsewhere)}).coding == "coder-a"


@pytest.mark.parametrize("value", ["local.env", "../other/.factory/local.env", "./x.env"])
def test_relative_factory_local_env_is_refused(tmp_path, monkeypatch, capsys, value):
    import oc_generate
    write(tmp_path, GOOD)
    monkeypatch.setenv("FACTORY_LOCAL_ENV", value)
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    assert "FACTORY_LOCAL_ENV" in str(error.value) and "full path" in str(error.value)
    assert oc_generate.main(["--check"], root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "FACTORY_LOCAL_ENV" in err and "full path" in err


def test_a_missing_factory_local_env_file_is_named_by_the_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_LOCAL_ENV", str(tmp_path / "gone.env"))
    with pytest.raises(local_models.LocalError) as error:
        local_models.load(tmp_path)
    assert "FACTORY_LOCAL_ENV" in str(error.value) and "gone.env" not in str(error.value)


def test_read_values_is_the_one_reader_of_the_local_file(tmp_path):
    (tmp_path / ".factory").mkdir()
    assert local_models.read_values(tmp_path, {}) == {}           # no file: no line
    (tmp_path / ".factory" / "local.env").write_text("# a note\nNEXT_MODEL=coding\n")
    assert local_models.read_values(tmp_path, {}) == {"NEXT_MODEL": "coding"}
    other = tmp_path / "private-folder" / "other.env"
    named = {local_models.PATH_VARIABLE: str(other)}
    with pytest.raises(local_models.LocalError, match="names is missing") as missing:
        local_models.read_values(tmp_path, named)
    assert "private-folder" not in str(missing.value)
    other.parent.mkdir()
    other.write_text("not a setting\n")
    with pytest.raises(local_models.LocalError, match="line 1: write NAME=value"):
        local_models.read_values(tmp_path, named)
    with pytest.raises(local_models.LocalError, match="must be a full path"):
        local_models.read_values(tmp_path, {local_models.PATH_VARIABLE: "relative.env"})
