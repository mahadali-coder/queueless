import spec_ids
from spec_format import parse_spec
from spec_ids import problems


def spec(text, path="docs/specs/m.md"):
    return parse_spec("## Acceptance points\n" + text, path)


def test_point_with_no_test_is_a_problem():
    assert problems([spec("- [ ] M-1: x\n")], {}) == [
        "docs/specs/m.md:2: M-1 has no test that names it "
        "(add `spec: M-1` to a test, or mark it (manual))"]


def test_manual_point_needs_no_test():
    assert problems([spec("- [ ] M-1 (manual): x\n")], {}) == []


def test_unknown_id_in_a_test():
    assert problems([], {"M-7": ["backend/tests/test_a.py:3"]}) == [
        "backend/tests/test_a.py:3: names M-7, which no spec has"]


def test_same_id_in_two_files_is_a_duplicate():
    out = problems([spec("- [ ] M-1: x\n"), spec("- [ ] M-1: y\n", "docs/specs/n.md")],
                   {"M-1": ["t:1"]})
    assert out == ["docs/specs/n.md:2: M-1 is also used in docs/specs/m.md:2"]


def test_loose_point_is_a_problem():
    assert problems([spec("- [ ] no id here\n")], {}) == [
        "docs/specs/m.md:2: this point has no id (form: `- [ ] AREA-1: text`)"]


def test_tags_only_in_test_files(tmp_path):
    (tmp_path / "backend/tests").mkdir(parents=True)
    (tmp_path / "backend/tests/test_a.py").write_text("# spec: M-1, M-2\n")
    (tmp_path / "backend/app.py").write_text("# spec: M-3\n")
    tags = spec_ids.test_tags(tmp_path, ["backend/tests/test_a.py", "backend/app.py"])
    assert tags == {"M-1": ["backend/tests/test_a.py:1"], "M-2": ["backend/tests/test_a.py:1"]}


def test_the_cli_skips_factory_like_the_gate(tmp_path, capsys):
    """Final review M3: the starter's own tooling tests hold literal ids that never count."""
    import subprocess
    (tmp_path / "docs" / "specs").mkdir(parents=True)
    (tmp_path / "docs" / "specs" / "m.md").write_text("## Acceptance points\n- [ ] M-1: x\n")
    (tmp_path / "backend" / "tests").mkdir(parents=True)
    (tmp_path / "backend" / "tests" / "test_m.py").write_text("# spec: M-1\n")
    (tmp_path / "factory" / "tests").mkdir(parents=True)
    (tmp_path / "factory" / "tests" / "test_x.py").write_text("# spec: M-9\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    assert spec_ids.main(["--root", str(tmp_path)]) == 0
    assert capsys.readouterr().err == ""
