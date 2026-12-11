"""docs/guides/tools.md: what each AI tool finds by itself (plan 7d, Task 6)."""
import re
from pathlib import Path

from tools import load_tools

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "guides" / "tools.md"
HEADER = "| Tool | Version tested | What works | What does not |"
ROWS = {"Claude Code": "claude-code", "Codex": "codex", "OpenCode": "opencode"}


def table_rows() -> dict[str, list[str]]:
    lines = GUIDE.read_text(encoding="utf-8").splitlines()
    start = lines.index(HEADER)
    assert re.fullmatch(r"\|(\s*-+\s*\|){4}", lines[start + 1].replace(":", "")), lines[start + 1]
    rows = {}
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 4, line
        rows[cells[0]] = cells
    return rows


def test_one_table_three_tools():
    text = GUIDE.read_text(encoding="utf-8")
    assert text.count(HEADER) == 1
    assert text.count("| Tool |") == 1
    assert list(table_rows()) == list(ROWS)


def test_versions_match_the_pins():
    pins = {tool.name: tool.version for tool in load_tools(ROOT / "factory" / "tools.yaml")}
    rows = table_rows()
    for row, name in ROWS.items():
        # The cell starts with the pin: "1.18.35" or "0.160.0 (pin); probed on 0.163.0".
        assert re.fullmatch(rf"{re.escape(pins[name])}( \(pin\); probed on \S+)?", rows[row][1]), \
            (row, pins[name], rows[row][1])


def test_languages_line():
    text = GUIDE.read_text(encoding="utf-8")
    assert ("Languages: the gate's commands are settings, so any language can be checked. The "
            "skeleton, the rules and the examples of this starter are Python and TypeScript "
            "only.") in text


LIMITS = ("Stop loop", "Per-agent local model", "Responses format")


def test_each_row_answers_the_three_limits():
    for row, cells in table_rows().items():
        text = " ".join(cells)
        for label in LIMITS:
            assert re.search(rf"{label}: (yes|no|not verified)\b", text), (row, label)


def test_roadmap_list_names_the_deferred_tools():
    text = GUIDE.read_text(encoding="utf-8")
    under = text.split(HEADER, 1)[1]
    start = under.index("Roadmap")
    section = under[start:].split("\n\n", 1)[0]
    for name in ("Copilot", "Cursor", "Gemini CLI", "Pi", "Kilo", "Cline", "Devin", "dsh"):
        assert re.search(rf"\b{re.escape(name)}\b", section), name
    assert "Run `make acceptance TOOL=<key>` before moving a pin." in under


def test_codex_row_lists_checkers_outside_the_session():
    not_working = table_rows()["Codex"][3]
    assert "checkers" in not_working and "inside the session" in not_working
    assert "ask:" in not_working
    assert "a Codex role's `sandbox_mode` is not applied" in not_working
