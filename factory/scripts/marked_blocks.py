"""The factory's marked block in a file it shares with the project.

`factory/install` writes only between its two marker lines. Everything outside them belongs
to the project and is never changed. Only these exact lines are markers: a line that merely
starts like one (another tool's, or a person's) is ordinary text.
"""
from __future__ import annotations

STYLES = {
    "md": ("<!-- factory layer: begin. Written by factory/install; edit outside this block -->",
           "<!-- factory layer: end -->"),
    "hash": ("# factory layer: begin. Written by factory/install; edit outside this block",
             "# factory layer: end"),
}


class MarkerError(Exception):
    """The markers are broken: a begin without an end, two begins, or an end first."""

    def __init__(self, message: str, line: int) -> None:
        super().__init__(message)
        self.line = line


def _find(text: str, style: str) -> tuple[int, int] | None:
    """The line numbers (from 0) of the begin and end markers, or None when there are none."""
    begin, end = STYLES[style]
    start = None
    found = None
    for number, line in enumerate(text.splitlines()):
        if line == begin:
            if start is not None or found is not None:
                raise MarkerError(f"line {number + 1}: a second begin marker of the factory "
                                  "layer", number + 1)
            start = number
        elif line == end:
            if start is None:
                raise MarkerError(f"line {number + 1}: an end marker of the factory layer "
                                  "before its begin marker", number + 1)
            if found is not None:
                raise MarkerError(f"line {number + 1}: a second end marker of the factory "
                                  "layer", number + 1)
            found = (start, number)
    if start is not None and found is None:
        raise MarkerError(f"line {start + 1}: a begin marker of the factory layer with no end "
                          "marker", start + 1)
    return found


def block_of(text: str, style: str) -> str | None:
    """The text between the markers (each line ending in a newline), or None with no markers."""
    found = _find(text, style)
    if found is None:
        return None
    lines = text.splitlines()
    inner = lines[found[0] + 1:found[1]]
    return "".join(line + "\n" for line in inner)


def with_block(text: str, block: str, style: str) -> str:
    """`text` with the block between the markers replaced by `block`, or, with no markers,
    the markers and the block added at the end after one empty line."""
    begin, end = STYLES[style]
    if block and not block.endswith("\n"):
        block += "\n"
    found = _find(text, style)
    if found is None:
        whole = f"{begin}\n{block}{end}\n"
        if not text:
            return whole
        return text + ("\n" if text.endswith("\n") else "\n\n") + whole
    lines = text.splitlines(keepends=True)
    return "".join(lines[:found[0] + 1]) + block + "".join(lines[found[1]:])


def without_block(text: str, style: str) -> str:
    """`text` with the markers and the block between them taken out. One empty line that the
    block was added after goes too. With no markers, the text as it is."""
    found = _find(text, style)
    if found is None:
        return text
    lines = text.splitlines(keepends=True)
    before, after = lines[:found[0]], lines[found[1] + 1:]
    if before and before[-1].strip() == "" and not after:
        before = before[:-1]
    return "".join(before) + "".join(after)
