"""The read job of the weekly drift check (issue #347): main as it is, file by file.

`spec_review_read.py --whole-main` asks the spec checker once per spec file (that spec, the test
files that name its points, the product files those tests import) and the docs checker once per
docs file (that doc and every spec), and writes findings.json for the publish job.
"""
from __future__ import annotations

import json
import os

import pytest

import drift_findings
import drift_read
import spec_review_read
from gate_helpers import git
from test_spec_review_read import answer, write

SPEC_M = "# M\n\n## Acceptance points\n\n- [ ] M-1: A title is at most 80 characters.\n"
SPEC_T = "# T\n\n## Acceptance points\n\n- [ ] T-1: A tag is one word.\n"
TEST_M = ("from app.notes import LIMIT\n\n\n# spec: M-1\ndef test_limit():\n"
          "    assert LIMIT == 80\n")
TEST_T = "from app.tags import split\n\n\n# spec: T-1\ndef test_one():\n    assert split\n"
README = "# App\n\nA title is at most 80 characters.\n"
CONFIG = {"SPEC_DIR": "docs/specs", "DOCS_PATHS": "README.md docs/guides"}


def repo(root, extra=None):
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    files = {"docs/specs/m.md": SPEC_M, "docs/specs/t.md": SPEC_T, "README.md": README,
             "backend/src/app/notes.py": "LIMIT = 120\n",
             "backend/src/app/tags.py": "def split(text):\n    return text.split()\n",
             "backend/src/app/unused.py": "UNUSED = 1\n",
             "backend/tests/test_notes.py": TEST_M, "backend/tests/test_tags.py": TEST_T,
             "backend/tests/test_untagged.py": "from app.unused import UNUSED\n",
             "factory/tests/test_factory.py": "# spec: M-1\nfrom app.unused import UNUSED\n",
             **(extra or {})}
    for name, text in files.items():
        write(root, name, text)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "main")
    return root


class Fake:
    def __init__(self, **answers):
        self.answers, self.sent = answers, []

    def __call__(self, text):
        self.sent.append(text)
        checker = "docs" if "You are the docs checker" in text else "spec"
        found = self.answers.get(checker, answer(checker))
        return found(text) if callable(found) else found

    def of(self, checker):
        word = "You are the docs checker" if checker == "docs" else "You are the spec checker"
        return [text for text in self.sent if word in text]


def run(root, fake, config=CONFIG):
    return drift_read.whole_main(root, fake, config=config)


def test_one_spec_call_per_spec_file_with_its_tests_and_their_product_files(tmp_path):
    fake = Fake()
    run(repo(tmp_path), fake)
    specs = fake.of("spec")
    assert len(specs) == 2
    m = next(text for text in specs if "### docs/specs/m.md" in text)
    assert "### backend/tests/test_notes.py" in m and "### backend/src/app/notes.py" in m
    assert "### docs/specs/t.md" not in m and "test_tags.py" not in m
    assert "unused.py" not in m and "test_untagged.py" not in m
    assert "factory/tests" not in m                # the starter's own code is never material
    assert "You are the spec checker" in m and "## Whole-main check" in m


def test_one_docs_call_per_docs_file_with_every_spec_and_no_code(tmp_path):
    fake = Fake()
    run(repo(tmp_path, {"docs/guides/start.md": "# Start\n\nRun it.\n"}), fake)
    docs = fake.of("docs")
    assert len(docs) == 2
    readme = next(text for text in docs if "### README.md" in text)
    assert "### docs/specs/m.md" in readme and "### docs/specs/t.md" in readme
    assert "### docs/guides/start.md" not in readme
    assert "notes.py" not in readme and "test_notes.py" not in readme


def test_the_prompts_come_from_the_scripts_own_tree(tmp_path):
    root = repo(tmp_path, {"factory/validators/spec.md": "---\nname: spec\n---\nPLANTED\n"})
    fake = Fake()
    run(root, fake)
    assert fake.sent and not any("PLANTED" in text for text in fake.sent)


def test_a_frontend_test_brings_the_files_it_imports_by_relative_path_or_alias(tmp_path):
    spec = "# W\n\n## Acceptance points\n\n- [ ] W-1: The page greets you.\n"
    test = ('import { greet } from "../lib/greet";\nimport Page from "@/app/page";\n'
            "// spec: W-1\n")
    root = repo(tmp_path, {"docs/specs/w.md": spec, "frontend/tests/greet.test.ts": test,
                           "frontend/lib/greet.ts": "export const greet = 1;\n",
                           "frontend/app/page.tsx": "export default function Page() {}\n",
                           "frontend/lib/other.ts": "export const other = 1;\n"})
    fake = Fake()
    run(root, fake)
    w = next(text for text in fake.of("spec") if "### docs/specs/w.md" in text)
    assert "### frontend/lib/greet.ts" in w and "### frontend/app/page.tsx" in w
    assert "other.ts" not in w


def _finding(evidence, severity="high"):
    return {"severity": severity, "file": "backend/src/app/notes.py", "line": 1,
            "issue": "M-1 is untrue", "evidence": evidence}


def test_a_quoted_high_finding_is_drift_of_that_spec_file(tmp_path):
    def spec(text):
        if "### docs/specs/m.md" in text:
            return answer("spec", "FAIL", [_finding(
                "- [ ] M-1: A title is at most 80 characters.\nLIMIT = 120")])
        return answer("spec")
    out = run(repo(tmp_path), Fake(spec=spec))
    loaded = drift_findings.load(json.dumps(out).encode())
    (entry,) = loaded.files
    assert entry.path == "docs/specs/m.md" and entry.checker == "spec"
    assert entry.state == "drift" and entry.findings[0].severity == "high"
    assert out["checked"] == 3                     # two spec files and README.md
    assert out["head"] == git(tmp_path, "rev-parse", "HEAD").strip()


def test_the_evidence_rule_drops_a_finding_that_quotes_nothing_there(tmp_path):
    fake = Fake(spec=answer("spec", "FAIL", [_finding("LIMIT = 999")]))
    assert run(repo(tmp_path), fake)["files"] == []


def test_low_findings_alone_are_not_drift(tmp_path):
    fake = Fake(spec=answer("spec", "WARN", [_finding("LIMIT = 120", "low")]))
    assert run(repo(tmp_path), fake)["files"] == []


def test_a_docs_finding_is_drift_of_that_doc(tmp_path):
    fake = Fake(docs=answer("docs", "FAIL", [{
        "severity": "medium", "file": "README.md", "line": 3, "issue": "x",
        "evidence": "A title is at most 80 characters."}]))
    out = run(repo(tmp_path), fake)
    assert [(f["path"], f["checker"]) for f in out["files"]] == [("README.md", "docs")]


def test_material_too_large_is_a_finding_for_that_file_and_no_call(tmp_path, monkeypatch):
    big = "# B\n\n## Acceptance points\n\n- [ ] B-1: " + "x" * 5000 + "\n"
    monkeypatch.setattr(drift_read, "MAX_INPUT_CHARS", 4000)
    root = repo(tmp_path, {"docs/specs/b.md": big})
    fake = Fake()
    out = run(root, fake)
    states = {f["path"]: f["state"] for f in out["files"]}
    assert states["docs/specs/b.md"] == "too_large"
    assert states["README.md"] == "too_large"       # README.md with every spec is too large
    assert not any("### docs/specs/b.md" in text for text in fake.of("spec"))
    assert len(fake.of("spec")) == 2 and fake.of("docs") == []
    assert "could not check: too large" in drift_read.TOO_LARGE


def test_product_files_that_do_not_fit_are_left_out_not_the_spec(tmp_path, monkeypatch):
    root = repo(tmp_path, {"backend/src/app/notes.py": "LIMIT = 120\n" + "#" * 3000 + "\n"})
    monkeypatch.setattr(drift_read, "MAX_INPUT_CHARS", 2500)
    fake = Fake()
    out = run(root, fake, {**CONFIG, "DOCS_PATHS": "none.md"})
    m = next(text for text in fake.of("spec") if "### docs/specs/m.md" in text)
    assert "### backend/tests/test_notes.py" in m and "### backend/src/app/notes.py" not in m
    assert out["files"] == []
    assert all(len(text) - len(text.split("## Whole-main check")[0]) <= 2500
               for text in fake.sent)


def test_a_linked_spec_file_stops_the_run_and_no_call_is_made(tmp_path):
    root = repo(tmp_path)
    os.symlink("/etc/hostname", root / "docs/specs/linked.md")
    with pytest.raises(drift_read.CannotRun) as stop:
        run(root, Fake(spec=lambda text: pytest.fail("no call")))
    assert "docs/specs/linked.md" in str(stop.value)


def test_a_linked_test_or_product_file_is_never_followed(tmp_path):
    root = repo(tmp_path)
    os.symlink("/etc/hostname", root / "backend/tests/test_link.py")
    (root / "backend/src/app/notes.py").unlink()
    os.symlink("/etc/hostname", root / "backend/src/app/notes.py")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "links")
    fake = Fake()
    run(root, fake)
    m = next(text for text in fake.of("spec") if "### docs/specs/m.md" in text)
    assert "### backend/src/app/notes.py" not in m and "test_link.py" not in m
    assert "/etc/hostname" not in "".join(fake.sent)


def test_a_model_that_cannot_be_asked_stops_the_run(tmp_path):
    def broken(text):
        raise OSError("down")
    with pytest.raises(drift_read.CannotRun):
        run(repo(tmp_path), broken)


def test_an_answer_that_breaks_the_contract_stops_the_run(tmp_path):
    with pytest.raises(drift_read.CannotRun):
        run(repo(tmp_path), Fake(spec="no json here"))


def test_no_spec_file_means_no_call(tmp_path):
    root = repo(tmp_path)
    for name in ("m.md", "t.md"):
        (root / "docs/specs" / name).unlink()
    out = run(root, Fake(spec=lambda t: pytest.fail("no call"), docs=lambda t: pytest.fail("no")))
    assert out["files"] == [] and out["checked"] == 0


def test_main_whole_main_writes_findings_json_the_publisher_accepts(tmp_path, monkeypatch):
    root = repo(tmp_path)
    monkeypatch.setattr(drift_read, "read_config", lambda path: CONFIG)
    out = tmp_path / "findings.json"
    code = spec_review_read.main(["--whole-main", "--root", str(root), "--out", str(out)],
                                 environ={"CHECKER_MODEL_URL": "https://m.example",
                                          "CHECKER_MODEL_NAME": "m", "CHECKER_MODEL_KEY": "k"},
                                 call=Fake())
    assert code == 0
    loaded = drift_findings.load(out.read_bytes())
    assert loaded.files == () and loaded.checked == 3


def test_main_whole_main_fails_and_writes_nothing_when_the_model_is_not_set(tmp_path, capsys,
                                                                           monkeypatch):
    root = repo(tmp_path)
    monkeypatch.setattr(drift_read, "read_config", lambda path: CONFIG)
    out = tmp_path / "findings.json"
    code = spec_review_read.main(["--whole-main", "--root", str(root), "--out", str(out)],
                                 environ={})
    assert code == 1 and not out.exists()
    said = capsys.readouterr().out
    assert "CHECKER_MODEL_URL" in said and "CHECKER_MODEL_NAME" in said
    assert "CHECKER_MODEL_KEY" not in said      # the key is optional (#365)


def test_main_without_whole_main_still_needs_base_head_and_author(tmp_path):
    with pytest.raises(SystemExit):
        spec_review_read.main(["--out", str(tmp_path / "r.json")], environ={})
