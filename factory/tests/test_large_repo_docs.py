from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDES = ROOT / "docs" / "guides"


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def under(text, heading, level="##"):
    """The text under one heading, up to the next heading of the same level or a higher one."""
    rest = text.split(f"\n{level} {heading}\n", 1)[1]
    stops = [f"\n{'#' * n} " for n in range(1, len(level) + 1)]
    for stop in stops:
        rest = rest.split(stop, 1)[0]
    return rest


def large_sentence(text):
    """The paragraph that starts "On a large repository:" ('' if there is none)."""
    for paragraph in text.split("\n\n"):
        if paragraph.lstrip("*").startswith("On a large repository:"):
            return paragraph
    return ""


def test_each_new_command_says_how_it_behaves_on_a_large_repository():
    gate = read("docs", "guides", "the-gate.md")
    cases = [
        ("make context-files",
         under(read("docs", "guides", "large-code-bases.md"), "make context-files")),
        ("make check-complete", under(gate, "Two stages")),
        ("gate parts", under(gate, "Gate parts")),
        ("two stages", under(gate, "Two stages")),
        ("readiness checks", under(read("docs", "guides", "readiness.md"), "The gate time limit")),
        ("installer", under(read("docs", "guides", "installing-into-a-repo.md"),
                            "Large repositories")),
    ]
    for name, text in cases:
        sentence = large_sentence(text)
        assert sentence, f"{name}: no sentence starting 'On a large repository:'"
        assert "read" in sentence, f"{name}: it does not say what the command reads"
    # Rule R8: where a part can be skipped, the sentence says "not run".
    for name in ("gate parts", "two stages"):
        text = dict(cases)[name]
        assert "`not run`" in large_sentence(text), f"{name}: no 'not run'"


def test_guide_sections():
    guide = read("docs", "guides", "large-code-bases.md")
    for heading in ("The map", "Folder context files", "Finding instead of reading",
                    "Gate parts and the two stages", "Old code without tests: the first month",
                    "What we do not solve", "What was proven, and on what"):
        assert f"\n## {heading}\n" in guide, heading


def test_the_new_file_gap_is_closed():
    # Issue #140 is fixed: a new, untracked file runs its part, and the guides say so.
    text = under(read("docs", "guides", "large-code-bases.md"), "What we do not solve")
    assert "#140" not in text
    assert "#140" not in read("docs", "STATUS.md")
    assert "a file an agent writes without `git add` runs its part" in read(
        "docs", "guides", "the-gate.md")


def test_proven_section_keeps_the_caveats():
    text = under(read("docs", "guides", "large-code-bases.md"), "What was proven, and on what")
    for part in ("Kubernetes", "v1.37.1", "Apache-2.0", "shared load", "not a rate",
                 "CI stages proven with no parts only", "not verified"):
        assert part in text, part


def test_status_says_where_proven():
    status = read("docs", "STATUS.md")
    assert "planned and not built" not in status
    for part in ("Kubernetes", "3,890,027", "CI stages proven with no parts only"):
        assert part in status, part


def test_the_docs_index_names_the_guide():
    assert "guides/large-code-bases.md" in read("docs", "README.md")
