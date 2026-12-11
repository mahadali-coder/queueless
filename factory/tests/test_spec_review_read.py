"""The CI read job of the spec review: spec and docs checkers on a PR, into review.json (#347)."""
import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

import spec_review_read
from gate_helpers import git
from spec_review_read import MAX_INPUT_CHARS, read

SPEC = "# Notes\n\n## Acceptance points\n\n- [ ] NOTE-1: A note title is at most 80 characters.\n"
OTHER = "# Tags\n\n## Acceptance points\n\n- [ ] TAG-1: A tag is one word.\n"
README = "# Notes app\n\nA note title is at most 80 characters.\n"
CODE = "backend/src/app/notes.py"
# This module's own settings (#380): a project's .factory/config.env holds its own DOCS_PATHS
# (set-up writes README.md and docs/<template>.md, no docs/guides), so no test reads it.
CONFIG = {"SPEC_DIR": "docs/specs", "DOCS_PATHS": "README.md docs/guides"}


@pytest.fixture(autouse=True)
def own_settings(monkeypatch):
    """`read` without `config`, and `main`, read the live config.env: here they get CONFIG."""
    monkeypatch.setattr(spec_review_read, "read_config", lambda path: dict(CONFIG))


def write(root, name, text):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def repo(tmp_path, files, change):
    """A repository with `files` at the base and `change` on top. Returns root, base, head."""
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    for name, text in {"docs/specs/notes.md": SPEC, "README.md": README,
                       CODE: "LIMIT = 80\n", **files}.items():
        write(tmp_path, name, text)
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    base = git(tmp_path, "rev-parse", "HEAD").strip()
    for name, text in change.items():
        write(tmp_path, name, text)
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "change")
    head = git(tmp_path, "rev-parse", "HEAD").strip()
    return SimpleNamespace(root=tmp_path, base=base, head=head)


@pytest.fixture
def product_change(tmp_path):
    return repo(tmp_path, {}, {CODE: "LIMIT = 120\n"})


def answer(checker, verdict="PASS", findings=()):
    return json.dumps({"validator": checker, "verdict": verdict, "findings": list(findings)})


class Fake:
    """A model: answers by the checker the prompt names, and keeps what it was sent."""

    def __init__(self, **answers):
        self.answers, self.sent = answers, []

    def __call__(self, text):
        self.sent.append(text)
        checker = "docs" if "You are the docs checker" in text else "spec"
        return self.answers.get(checker, answer(checker))


def never(text):
    raise AssertionError("no call may be made")


def finding(evidence, severity="high"):
    return {"severity": severity, "file": CODE, "line": 1, "issue": "NOTE-1 is now untrue",
            "evidence": evidence}


def test_findings_need_quotes(product_change):
    r = product_change
    fake = Fake(spec=answer("spec", "FAIL", [finding("LIMIT = 999")]))
    out = read(r.root, r.base, r.head, "", "alice", fake)
    assert out["findings"] == [] and out["state"] == "reviewed"
    assert out["head"] == r.head


def test_a_quoted_finding_is_kept_with_its_checker(product_change):
    r = product_change
    quote = "- [ ] NOTE-1: A note title is at most 80 characters.\nLIMIT = 120"
    fake = Fake(spec=answer("spec", "FAIL", [finding(quote)]),
                docs=answer("docs", "FAIL", [finding("A note title is at most 80 characters.",
                                                     "medium")]))
    out = read(r.root, r.base, r.head, "", "alice", fake)
    assert [(f["checker"], f["severity"]) for f in out["findings"]] == [("spec", "high"),
                                                                        ("docs", "medium")]
    assert out["findings"][0]["evidence"] == quote
    assert len(fake.sent) == 2
    spec_text, docs_text = fake.sent
    assert "LIMIT = 120" in spec_text and "### docs/specs/notes.md" in spec_text
    assert "### README.md" not in spec_text
    assert "### README.md" in docs_text and "### docs/specs/notes.md" not in docs_text


def test_the_factorys_own_files_are_not_sent(tmp_path):
    r = repo(tmp_path, {}, {CODE: "LIMIT = 120\n", "factory/scripts/x.py": "SECRET_PLAN = 1\n"})
    fake = Fake()
    read(r.root, r.base, r.head, "", "alice", fake)
    assert fake.sent and not any("SECRET_PLAN" in text for text in fake.sent)


def test_too_large_is_said(tmp_path):
    big = "word " * (MAX_INPUT_CHARS // 4)
    r = repo(tmp_path, {}, {CODE: "LIMIT = 120\n", "docs/guides/big.md": big})
    out = read(r.root, r.base, r.head, "", "alice", never, config=CONFIG)
    assert out["state"] == "too_large" and "too large to review" in out["note"]
    assert out["findings"] == []


def test_too_large_sends_only_the_specs_the_tests_and_the_approved_comment_name(tmp_path):
    big = OTHER + ("filler line\n" * (MAX_INPUT_CHARS // 12))
    third = "# Third\n\n## Acceptance points\n\n- [ ] THR-1: x\n"
    r = repo(tmp_path, {"docs/specs/tags.md": big, "docs/specs/third.md": third},
             {CODE: "LIMIT = 120\n", "backend/tests/test_notes.py": "# spec: NOTE-1\n"})
    comment = "## Spec changes\n\n### docs/specs/third.md\n\n## Acceptance points\n"
    fake = Fake()
    out = read(r.root, r.base, r.head, "", "alice", fake, approved_comment=comment)
    assert out["state"] == "reviewed"
    spec_text = fake.sent[0]
    assert "### docs/specs/notes.md" in spec_text and "### docs/specs/third.md" in spec_text
    assert "filler line" not in spec_text


def test_a_broken_approved_comment_names_no_spec(tmp_path):
    big = OTHER + ("filler line\n" * (MAX_INPUT_CHARS // 12))
    r = repo(tmp_path, {"docs/specs/tags.md": big}, {CODE: "LIMIT = 120\n"})
    out = read(r.root, r.base, r.head, "", "alice", never, approved_comment="no heading")
    assert out["state"] == "too_large" and out["findings"] == []


def test_too_large_with_no_tags_and_no_approved_comment_is_too_large(tmp_path):
    big = OTHER + ("filler line\n" * (MAX_INPUT_CHARS // 12))
    r = repo(tmp_path, {"docs/specs/tags.md": big}, {CODE: "LIMIT = 120\n"})
    out = read(r.root, r.base, r.head, "", "alice", never)
    assert out["state"] == "too_large" and "names a spec file" in out["note"]


MARKER = "runner-secret-7f3a"


def refused(r, link):
    out = read(r.root, r.base, r.head, "", "alice", never, config=CONFIG)
    assert out["state"] == "cannot_run" and link in out["note"]
    assert MARKER not in json.dumps(out)


def test_a_spec_link_to_a_file_outside_the_repository_is_refused(tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "environ"
    outside.write_text(f"KEY={MARKER}\n")
    r = repo(tmp_path_factory.mktemp("repo"), {}, {CODE: "LIMIT = 120\n"})
    (r.root / "docs/specs/x.md").symlink_to(outside)
    refused(r, "docs/specs/x.md")


def test_a_docs_link_to_git_config_is_refused(product_change):
    r = product_change
    git(r.root, "config", "http.extraheader", f"AUTHORIZATION: basic {MARKER}")
    (r.root / "docs/guides").mkdir(parents=True)
    (r.root / "docs/guides/c.md").symlink_to(r.root / ".git/config")
    refused(r, "docs/guides/c.md")


def test_a_linked_docs_folder_is_refused(tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "a.md").write_text(f"{MARKER}\n")
    r = repo(tmp_path_factory.mktemp("repo"), {}, {CODE: "LIMIT = 120\n"})
    (r.root / "docs/guides").symlink_to(outside, target_is_directory=True)
    refused(r, "docs/guides")


def test_a_bot_pr_with_no_changed_file_cannot_run(product_change):
    r = product_change
    out = read(r.root, r.head, r.head, "", "dependabot[bot]", never)
    assert out["state"] == "cannot_run"


def test_dependabot_lockfile_only(tmp_path):
    r = repo(tmp_path, {"uv.lock": "a\n"}, {"uv.lock": "b\n", "backend/requirements-dev.txt": "x\n",
                                          ".github/workflows/ci.yml": "on: push\n"})
    out = read(r.root, r.base, r.head, "", "dependabot[bot]", never)
    assert out["state"] == "bot_deps_only" and out["findings"] == []


def test_bot_changing_product_code_cannot_run(product_change):
    r = product_change
    out = read(r.root, r.base, r.head, "", "dependabot[bot]", never)
    assert out["state"] == "cannot_run"
    assert "a person reviews" in out["note"] and "override" in out["note"]


def test_a_person_changing_a_lockfile_is_reviewed(tmp_path):
    r = repo(tmp_path, {"uv.lock": "a\n"}, {"uv.lock": "b\n"})
    out = read(r.root, r.base, r.head, "", "alice", never)
    assert out["state"] == "reviewed" and out["spec_change"] == "ok"


def test_spec_change_read_from_body(product_change):
    r = product_change
    out = read(r.root, r.base, r.head, "No spec change: refactor only", "alice", Fake())
    assert out["spec_change"] == "no-change:refactor only"


def test_spec_change_read_from_the_approved_comment(product_change):
    r = product_change
    comment = "## Spec changes\n\nNo spec change: a rename\n"
    out = read(r.root, r.base, r.head, "", "alice", Fake(), approved_comment=comment)
    assert out["spec_change"] == "no-change:a rename"


def test_spec_change_missing_and_ok(product_change, tmp_path_factory):
    r = product_change
    assert read(r.root, r.base, r.head, "No spec change:  ", "alice",
                Fake())["spec_change"] == "missing"
    other = repo(tmp_path_factory.mktemp("o"), {},
                 {CODE: "LIMIT = 120\n", "docs/specs/notes.md": SPEC.replace("80", "120")})
    assert read(other.root, other.base, other.head, "", "alice", Fake())["spec_change"] == "ok"


def test_an_answer_that_breaks_the_contract_cannot_run(product_change):
    r = product_change
    out = read(r.root, r.base, r.head, "", "alice", Fake(spec="I think it is fine."))
    assert out["state"] == "cannot_run" and "spec" in out["note"]


def test_a_call_that_fails_cannot_run(product_change):
    def broken(text):
        raise urllib.error.URLError("down")
    r = product_change
    out = read(r.root, r.base, r.head, "", "alice", broken)
    assert out["state"] == "cannot_run" and "could not be reached" in out["note"]


def test_nothing_to_review_makes_no_call(tmp_path):
    r = repo(tmp_path, {}, {"Makefile": "all:\n"})
    out = read(r.root, r.base, r.head, "", "alice", never)
    assert out["state"] == "reviewed" and out["findings"] == []


def test_main_without_model_settings_names_the_missing_ones(product_change, capsys):
    r = product_change
    out = r.root / "review.json"
    code = spec_review_read.main(["--root", str(r.root), "--base", r.base, "--head", r.head,
                                  "--author", "alice", "--out", str(out)],
                                 environ={"CHECKER_MODEL_KEY": "sk-not-shown"})
    review = json.loads(out.read_text())
    assert code == 0 and review["state"] == "cannot_run" and review["head"] == r.head
    assert "CHECKER_MODEL_URL" in review["note"] and "CHECKER_MODEL_NAME" in review["note"]
    assert "CHECKER_MODEL_KEY" not in review["note"]
    assert "sk-not-shown" not in capsys.readouterr().out + out.read_text()


def test_main_calls_the_endpoint_and_reads_the_files(product_change, tmp_path, monkeypatch):
    r = product_change
    seen = []

    def post(url, headers, body, timeout):
        seen.append((url, headers, json.loads(body), timeout))
        text = json.loads(body)["messages"][0]["content"]
        checker = "docs" if "You are the docs checker" in text else "spec"
        return json.dumps({"choices": [{"message": {"content": answer(checker)}}]})

    monkeypatch.setattr(spec_review_read.checker_model, "_post", post)
    body, comment = tmp_path / "body.txt", tmp_path / "comment.txt"
    body.write_text("No spec change: tidy\n")
    comment.write_text("## Spec changes\n\nNo spec change: other\n")
    out = tmp_path / "review.json"
    env = {"CHECKER_MODEL_URL": "https://models.example/v1/", "CHECKER_MODEL_NAME": "m",
           "CHECKER_MODEL_KEY": "sk-secret"}
    code = spec_review_read.main(["--root", str(r.root), "--base", r.base, "--head", r.head,
                                  "--author", "alice", "--pr-body-file", str(body),
                                  "--approved-comment-file", str(comment), "--out", str(out)],
                                 environ=env)
    review = json.loads(out.read_text())
    assert code == 0 and review["state"] == "reviewed"
    assert review["spec_change"] == "no-change:tidy"
    url, headers, sent, timeout = seen[0]
    assert url == "https://models.example/v1/chat/completions"
    assert headers["Authorization"] == "Bearer sk-secret" and sent["model"] == "m"
    assert timeout == spec_review_read.checker_model.LIMIT_SECONDS
    assert "sk-secret" not in out.read_text()


def test_plain_http_to_a_public_host_is_refused(product_change, tmp_path, monkeypatch):
    r = product_change
    monkeypatch.setattr(spec_review_read.checker_model, "_resolve", lambda host: ["8.8.8.8"])
    out = tmp_path / "review.json"
    env = {"CHECKER_MODEL_URL": "http://models.example/v1", "CHECKER_MODEL_NAME": "m",
           "CHECKER_MODEL_KEY": "k"}
    spec_review_read.main(["--root", str(r.root), "--base", r.base, "--head", r.head,
                           "--author", "alice", "--out", str(out)], environ=env)
    review = json.loads(out.read_text())
    assert review["state"] == "cannot_run" and "CHECKER_MODEL_URL" in review["note"]


def test_the_model_client_never_follows_a_redirect():
    import checker_model
    handler = checker_model._NoRedirect()
    request = io.BytesIO()
    assert handler.redirect_request(request, None, 302, "Found", {}, "https://elsewhere") is None


def test_main_writes_cannot_run_on_a_spec_that_is_not_utf8(product_change, capsys):
    r = product_change
    (r.root / "docs/specs/bad.md").write_bytes(b"# Bad\n\n\xff\xfe secret words\n")
    out = r.root / "review.json"
    code = spec_review_read.main(["--root", str(r.root), "--base", r.base, "--head", r.head,
                                  "--author", "alice", "--out", str(out)],
                                 environ={"CHECKER_MODEL_URL": "https://example.invalid/v1",
                                          "CHECKER_MODEL_NAME": "m", "CHECKER_MODEL_KEY": "k"})
    review = json.loads(out.read_text())
    assert code == 0 and review["state"] == "cannot_run"
    assert review["note"] == "the review could not run (UnicodeDecodeError)"
    assert "secret words" not in out.read_text() + capsys.readouterr().out


def test_gitattributes_cannot_hide_the_change_from_the_checkers(tmp_path):
    # Fix round 1, M5: `* -diff` would make git print "Binary files differ" instead.
    r = repo(tmp_path, {".gitattributes": "* -diff\n"}, {CODE: "LIMIT = 120\n"})
    fake = Fake()
    read(r.root, r.base, r.head, "", "alice", fake)
    assert fake.sent and all("LIMIT = 120" in text for text in fake.sent)
    assert not any("Binary files" in text for text in fake.sent)


def test_main_binds_the_review_to_the_pull_request(product_change, capsys):
    # Fix round 1, C1: the judge checks these against the PR it posts for.
    r = product_change
    out = r.root / "review.json"
    code = spec_review_read.main(["--root", str(r.root), "--base", r.base, "--head", r.head,
                                  "--author", "alice", "--pr", "7", "--base-ref", "main",
                                  "--out", str(out)], environ={})
    review = json.loads(out.read_text())
    assert code == 0 and review["pr"] == 7 and review["base_ref"] == "main"
    with pytest.raises(SystemExit):
        spec_review_read.main(["--base", r.base, "--head", r.head, "--author", "a",
                               "--pr", "7; rm", "--out", str(out)], environ={})


def test_too_large_docs_send_only_the_docs_the_change_touches(tmp_path):
    """#363: a new project's DOCS_PATHS once named the starter's docs/guides, four times the
    limit; the review now runs with the docs the change touches."""
    guides = {f"docs/guides/g{i}.md": "factory guide line\n" * (MAX_INPUT_CHARS // 40)
              for i in range(10)}
    r = repo(tmp_path, guides, {CODE: "LIMIT = 120\n", "README.md": README + "More.\n"})
    config = CONFIG
    fake = Fake()
    out = read(r.root, r.base, r.head, "", "alice", fake, config=config)
    assert out["state"] == "reviewed", out["note"]
    assert "only the docs files the change touches" in out["note"]
    docs_text = fake.sent[1]
    assert "### README.md" in docs_text and "factory guide line" not in docs_text


def test_too_large_docs_the_change_does_not_touch_are_not_sent(tmp_path):
    guides = {f"docs/guides/g{i}.md": "factory guide line\n" * (MAX_INPUT_CHARS // 40)
              for i in range(10)}
    r = repo(tmp_path, guides, {CODE: "LIMIT = 120\n"})
    config = CONFIG
    fake = Fake()
    out = read(r.root, r.base, r.head, "", "alice", fake, config=config)
    assert out["state"] == "reviewed" and len(fake.sent) == 1          # the spec checker only
    assert "docs: not asked" not in out["note"]
    assert "only the docs files the change touches" in out["note"]
