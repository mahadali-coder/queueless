import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The note may be empty, written as "| |".
ROW = re.compile(r"^\| (\d+) \| ([^|]+) \| (\w+) \|([^|]*)\|$")


def rows():
    text = (ROOT / "docs" / "STATUS.md").read_text()
    return [match.groups() for line in text.splitlines() if (match := ROW.match(line))]


def test_all_27_practices_are_listed_in_order():
    assert [int(number) for number, *_ in rows()] == list(range(1, 28))


def test_every_row_has_a_known_label():
    for number, practice, label, _ in rows():
        assert label in ("Works", "Beta", "Roadmap"), f"practice {number} ({practice.strip()})"


def test_works_is_only_for_what_is_built_and_enforced():
    # A practice that is only written down, or left to another tool, is Beta at most.
    works = [int(number) for number, _, label, _ in rows() if label == "Works"]
    assert works == [7]
