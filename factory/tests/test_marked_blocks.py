"""The factory's marked block in a shared file."""
import pytest

from marked_blocks import STYLES, MarkerError, block_of, with_block, without_block

BEGIN, END = STYLES["hash"]


def test_no_markers_gives_none():
    assert block_of("all:\n", "hash") is None


def test_added_at_the_end_after_one_empty_line():
    assert with_block("all:\n", "include x\n", "hash") == f"all:\n\n{BEGIN}\ninclude x\n{END}\n"
    assert with_block("all:", "include x\n", "hash") == f"all:\n\n{BEGIN}\ninclude x\n{END}\n"
    assert with_block("", "include x\n", "hash") == f"{BEGIN}\ninclude x\n{END}\n"


def test_replaced_and_text_outside_unchanged_byte_for_byte():
    text = f"top \r\n\n{BEGIN}\nold\n{END}\nafter\ttab\n  last"
    new = with_block(text, "new\nlines\n", "hash")
    assert new == f"top \r\n\n{BEGIN}\nnew\nlines\n{END}\nafter\ttab\n  last"
    assert block_of(new, "hash") == "new\nlines\n"


def test_md_style():
    begin, end = STYLES["md"]
    text = with_block("# Rules\n", "@AGENTS.md\n", "md")
    assert text == f"# Rules\n\n{begin}\n@AGENTS.md\n{end}\n"
    assert block_of(text, "md") == "@AGENTS.md\n"


@pytest.mark.parametrize("text, line", [
    (f"a\n{BEGIN}\nb\n", 2),                          # a begin without an end
    (f"{BEGIN}\n{BEGIN}\n{END}\n", 2),                # two begins
    (f"a\n{END}\n{BEGIN}\n", 2),                      # an end first
    (f"{BEGIN}\n{END}\n{BEGIN}\n{END}\n", 3),         # two blocks
])
def test_broken_markers_name_the_line(text, line):
    with pytest.raises(MarkerError) as caught:
        block_of(text, "hash")
    assert caught.value.line == line and f"line {line}" in str(caught.value)


def test_only_the_exact_marker_lines_count():
    # Another tool's markers that start the same way are ordinary text (plan 7d's map).
    text = ("<!-- factory map: begin. A person fills this in -->\nmap\n<!-- factory map: end -->\n"
            "# factory layer: begin, but not ours\n")
    assert block_of(text, "md") is None and block_of(text, "hash") is None


def test_without_block_takes_out_the_block_and_its_empty_line():
    text = with_block("all:\n", "include x\n", "hash")
    assert without_block(text, "hash") == "all:\n"
    assert without_block("all:\n", "hash") == "all:\n"
