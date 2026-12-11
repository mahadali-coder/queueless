from spec_format import load_specs, normal, parse_spec


def test_points_with_ids_and_manual():
    spec = parse_spec("# Msg\n\n## Acceptance points\n\n- [ ] MSG-1: A child sends a message.\n"
                      "- [x] MSG-2 (manual): The wording is friendly.\n", "docs/specs/msg.md")
    got = [(p.id, p.manual, p.line) for p in spec.points]
    assert got == [("MSG-1", False, 5), ("MSG-2", True, 6)]
    assert spec.points[0].text == "A child sends a message."
    assert spec.loose == []


def test_point_without_id_is_loose():
    spec = parse_spec("## Acceptance points\n\n- [ ] A child sends a message.\n", "a.md")
    assert spec.points == [] and spec.loose == [3]


def test_points_outside_the_heading_are_ignored():
    spec = parse_spec("## Notes\n\n- [ ] MSG-9: not a point\n", "a.md")
    assert spec.points == [] and spec.loose == []


def test_sections_keep_their_heading():
    spec = parse_spec("# T\nintro\n## A\none\n## B\ntwo\n", "a.md")
    assert spec.sections == {"## A": "## A\none\n", "## B": "## B\ntwo\n"}


def test_normal_ignores_line_endings_and_trailing_space():
    assert normal("a  \r\nb\n\n\n") == normal("a\nb") == "a\nb\n"


def test_load_specs_skips_readme(tmp_path):
    (tmp_path / "docs/specs").mkdir(parents=True)
    (tmp_path / "docs/specs/README.md").write_text("## Acceptance points\n- [ ] X-1: no\n")
    (tmp_path / "docs/specs/b.md").write_text("## Acceptance points\n- [ ] B-1: yes\n")
    assert [s.path for s in load_specs(tmp_path, "docs/specs")] == ["docs/specs/b.md"]


def test_normal_turns_every_line_boundary_into_lf():
    assert normal("a\rb c d\x0be\x0cf\x85g\x1ch  \r\n") == "a\nb\nc\nd\ne\nf\ng\nh\n"


def test_parse_spec_sees_a_heading_after_a_lone_cr():
    assert list(parse_spec("## A\nx\r## B\ny\n", "m.md").sections) == ["## A", "## B"]
