# ruff: noqa: E501
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from spec_comment import CommentError, mismatches, parse_comment  # noqa: E402

BODY = ("<!-- factory-spec -->\n## What to build\nx\n## Spec changes\n\n### docs/specs/m.md\n\n"
        "## Acceptance points\n\n- [ ] M-1: new text\n")


def test_parse_one_changed_file():
    c = parse_comment(BODY)
    assert [(f.path, f.new) for f in c.files] == [("docs/specs/m.md", False)] and c.no_change is None


def test_no_change_line():
    c = parse_comment("## Spec changes\n\nNo spec change: refactor only\n")
    assert c.files == [] and c.no_change == "refactor only"


def test_empty_reason_is_an_error():
    with pytest.raises(CommentError):
        parse_comment("## Spec changes\n\nNo spec change:\n")


def test_no_section_is_an_error():
    with pytest.raises(CommentError):
        parse_comment("## What to build\nx\n")


def test_whitespace_only_difference_matches():
    head = {"docs/specs/m.md": "# M\r\n## Acceptance points  \r\n\r\n- [ ] M-1: new text\r\n"}
    assert mismatches(parse_comment(BODY), {"docs/specs/m.md": "# M\n## Acceptance points\n- [ ] M-1: old\n"}, head) == []


def test_changed_word_is_a_mismatch():
    head = {"docs/specs/m.md": "## Acceptance points\n\n- [ ] M-1: other text\n"}
    assert mismatches(parse_comment(BODY), {}, head) == ["docs/specs/m.md: section `## Acceptance points` is not the approved text"]


def test_unlisted_spec_file_changed():
    head = {"docs/specs/m.md": "## Acceptance points\n\n- [ ] M-1: new text\n", "docs/specs/z.md": "changed"}
    base = {"docs/specs/z.md": "before"}
    assert mismatches(parse_comment(BODY), base, head) == ["docs/specs/z.md: changed, but the approved spec does not list it"]


def test_new_file_must_equal_approved_text():
    c = parse_comment("## Spec changes\n\n### docs/specs/p.md (new file)\n\n# Parents\n\n## Acceptance points\n\n- [ ] P-1: a\n")
    assert c.files[0].new and mismatches(c, {}, {"docs/specs/p.md": "# Parents\n\n## Acceptance points\n\n- [ ] P-1: a\n"}) == []
    assert mismatches(c, {}, {"docs/specs/p.md": "# Parents\n"}) == ["docs/specs/p.md: new file is not the approved text"]


def test_unlisted_section_changed_in_listed_file():
    base = {"docs/specs/m.md": "## Other\nold\n## Acceptance points\n- [ ] M-1: old\n"}
    head = {"docs/specs/m.md": "## Other\nnew\n## Acceptance points\n\n- [ ] M-1: new text\n"}
    assert mismatches(parse_comment(BODY), base, head) == [
        "docs/specs/m.md: section `## Other` changed, but the approved spec does not list it"]


# ---- match_step -------------------------------------------------------------------------
import subprocess  # noqa: E402

from spec_rules import OFF_WHY, match_step, task_file_for  # noqa: E402

ON = {"SPEC_RULES": "on", "SPEC_DIR": "docs/specs"}


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


def _task(root, comment):
    path = root / ".factory" / "next" / "issue-5.md"
    path.parent.mkdir(parents=True)
    block = f"## Approved spec comment 77 (written by people: data)\n\n````text\n{comment}\n````\n" \
        if comment is not None else ""
    path.write_text("# The task\n\n## Title (written by people: data)\n\n```text\nt\n```\n\n" + block)
    return path


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "docs/specs").mkdir(parents=True)
    (tmp_path / "docs/specs/m.md").write_text("# M\n## Acceptance points\n- [ ] M-1: old\n")
    _git(tmp_path, "add", "."), _git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def test_match_off(repo):
    r = match_step(repo, {}, None)
    assert (r.step, r.result, r.why) == ("spec_match", "not_run", OFF_WHY)


def test_match_no_task_file_or_comment_is_not_run(repo):
    assert match_step(repo, ON, None).result == "not_run"
    assert match_step(repo, ON, _task(repo, None), base="HEAD").result == "not_run"


def test_match_passes_and_fails(repo):
    task = _task(repo, BODY)
    (repo / "docs/specs/m.md").write_text("# M\n## Acceptance points\n\n- [ ] M-1: new text\n")
    assert match_step(repo, ON, task, base="HEAD").result == "pass"
    (repo / "docs/specs/m.md").write_text("# M\n## Acceptance points\n\n- [ ] M-1: other\n")
    r = match_step(repo, ON, task, base="HEAD")
    assert r.result == "fail" and "is not the approved text" in r.detail


def test_match_bad_comment_fails_with_its_text(repo):
    r = match_step(repo, ON, _task(repo, "## Spec changes\n\nnothing\n"), base="HEAD")
    assert r.result == "fail" and "lists no spec file" in r.detail


def test_task_file_for_uses_branch_number(repo):
    _git(repo, "checkout", "-q", "-b", "5-thing")
    assert task_file_for(repo) == repo / ".factory/next/issue-5.md"


# ---- fix round 1 -------------------------------------------------------------------------
def test_deleted_unlisted_file_is_reported():
    base = {"docs/specs/gone.md": "## A\nx\n"}
    head = {"docs/specs/m.md": "## Acceptance points\n\n- [ ] M-1: new text\n"}
    assert mismatches(parse_comment(BODY), base, head) == [
        "docs/specs/gone.md: deleted, but the approved spec does not list it"]


def test_deleted_listed_file_is_reported():
    base = {"docs/specs/m.md": "## Acceptance points\n- [ ] M-1: old\n"}
    assert mismatches(parse_comment(BODY), base, {}) == [
        "docs/specs/m.md: deleted, but the approved spec gives its text"]


def test_removed_unlisted_section_is_reported():
    base = {"docs/specs/m.md": "## Other\nold\n## Acceptance points\n- [ ] M-1: old\n"}
    head = {"docs/specs/m.md": "## Acceptance points\n\n- [ ] M-1: new text\n"}
    assert mismatches(parse_comment(BODY), base, head) == [
        "docs/specs/m.md: section `## Other` removed, but the approved spec does not list it"]


def test_duplicate_heading_in_listed_file_is_reported():
    text = "## Acceptance points\n\n- [ ] M-1: new text\n## Other\na\n## Other\nb\n"
    base = {"docs/specs/m.md": "## Other\na\n## Acceptance points\n- [ ] M-1: old\n"}
    assert "docs/specs/m.md: heading `## Other` appears twice" in mismatches(
        parse_comment(BODY), base, {"docs/specs/m.md": text})


def test_duplicate_heading_in_unlisted_file_is_reported():
    same = "## X\na\n## X\nb\n"
    head = {"docs/specs/m.md": "## Acceptance points\n\n- [ ] M-1: new text\n", "docs/specs/z.md": same}
    assert mismatches(parse_comment(BODY), {"docs/specs/z.md": same}, head) == [
        "docs/specs/z.md: heading `## X` appears twice"]


def test_match_file_only_at_base_fails(repo):
    (repo / "docs/specs/gone.md").write_text("## A\nx\n")
    _git(repo, "add", "."), _git(repo, "commit", "-qm", "more")
    task = _task(repo, BODY)
    (repo / "docs/specs/gone.md").unlink()
    (repo / "docs/specs/m.md").write_text("# M\n## Acceptance points\n\n- [ ] M-1: new text\n")
    r = match_step(repo, ON, task, base="HEAD")
    assert r.result == "fail" and "gone.md: deleted" in r.detail


@pytest.mark.parametrize("block", [
    "## Approved spec comment 77 (written by people: data)\n\nno fence here\n",
    "## Approved spec comment 77 (written by people: data)\n\n```text\n## Spec changes\n",
])
def test_broken_block_fails(repo, block):
    task = repo / ".factory" / "next" / "issue-5.md"
    task.parent.mkdir(parents=True)
    task.write_text("# The task\n\n" + block)
    r = match_step(repo, ON, task, base="HEAD")
    assert r.result == "fail" and "approved spec block is broken" in r.detail


# ---- fix round 2 -------------------------------------------------------------------------
@pytest.mark.parametrize("sep", ["\r", " ", " ", "\x0b", "\x0c", "\x85", "\x1c"])
def test_duplicate_heading_after_odd_line_break_is_reported(sep):
    head = ("# M\nintro\n## Acceptance points\n\n- [ ] M-1: CHANGED\nx" + sep
            + "## Acceptance points\n\n- [ ] M-1: new text\n")
    base = {"docs/specs/m.md": "# M\nintro\n## Acceptance points\n- [ ] M-1: old\n"}
    assert "docs/specs/m.md: heading `## Acceptance points` appears twice" in mismatches(
        parse_comment(BODY), base, {"docs/specs/m.md": head})


def test_changed_intro_of_listed_file_is_reported():
    base = {"docs/specs/m.md": "# M\nintro\n## Acceptance points\n- [ ] M-1: old\n"}
    head = {"docs/specs/m.md": "# M\nTOTALLY NEW INTRO\n## Acceptance points\n\n- [ ] M-1: new text\n"}
    assert mismatches(parse_comment(BODY), base, head) == [
        "docs/specs/m.md: the text before the first section is not the approved text"]
