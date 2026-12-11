"""docs/guides/weekly-review.md: the thirty-minute weekly review."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "guides" / "weekly-review.md"
FIELDS = ["Who / approved by", "Did / expected", "Proof", "Time and AI cost",
          "Problems and fixes", "Tools added or changed", "Lesson"]


def text():
    return GUIDE.read_text()


def test_the_guide_has_the_steps():
    t = text()
    assert "30 minutes" in t
    assert "make report" in t and "make budget" in t
    assert "REPORT_DIR" in t
    assert "first week of a month" in t and "bill check" in t
    assert "pick one thing to improve" in t.lower()
    assert "progress entry" in t


def test_the_guide_names_the_fields_of_the_entry_or_the_template_that_has_them():
    t = text()
    assert "eight" in t
    assert "docs/guides/recording-progress.md" in t
    assert "progress/PROGRESS.md" in t


def test_the_guide_says_subscription_costs_are_usage_not_money():
    t = text()
    assert "BILLING=subscription" in t
    assert "not money" in t


def test_the_guide_is_short_and_has_no_handle():
    t = text()
    assert len(t.splitlines()) <= 60
    assert not re.search(r"@\w", t)


@pytest.mark.starter_only
def test_the_readme_links_to_the_guide():
    assert "](docs/README.md)" in (ROOT / "README.md").read_text()
    assert "](guides/weekly-review.md)" in (ROOT / "docs" / "README.md").read_text()
