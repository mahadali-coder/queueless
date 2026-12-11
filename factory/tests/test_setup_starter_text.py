"""The text edits of `factory-setup`, tried on the repository's real files."""
import re
from pathlib import Path

import pytest
from setup import starter_text as text

ROOT = Path(__file__).resolve().parents[2]


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def starter_service_yaml() -> str:
    """The real file with the starter's placeholder put back on its two owner lines."""
    return re.sub(r'^(owner|alert_owner): "[^"]*"', r'\1: "@<owner>"',
                  read("deploy/service.yaml"), flags=re.M)


def starter_owner_table() -> str:
    """The real README with the starter's placeholder put back in its two owner rows."""
    return re.sub(r"^(\| (?:Service|Alert) owner [^\n]*\| `(?:alert_)?owner` \| )`[^`]*` \|$",
                  r"\1`@<owner>` |", read("deploy/README.md"), flags=re.M)


def starter_config() -> str:
    """The real settings file with the lines setup fills in put back as the starter has them."""
    config = re.sub(r"^BILLING=.*$", "BILLING=", read(".factory/config.env"), flags=re.M)
    return re.sub(r"^# ?SECOND_REVIEWER=.*$|^SECOND_REVIEWER=.*$", "# SECOND_REVIEWER=codex",
                  config, flags=re.M)


def test_set_codeowners_changes_every_rule_and_no_comment():
    old = read("CODEOWNERS")
    new = text.set_codeowners(old, "@acme/leads")
    logins = {w for line in old.splitlines() if line.strip() and not line.startswith("#")
              for w in line.split()[1:]} - {"@acme/leads"}
    assert len(new.splitlines()) == len(old.splitlines())
    for before, after in zip(old.splitlines(), new.splitlines(), strict=True):
        if before.startswith("#") or not before.strip():
            assert after == before
        else:
            assert after.endswith("@acme/leads") and not logins & set(after.split())
            assert after.split()[0] == before.split()[0]
    assert logins or "@acme/leads" in old


def test_set_codeowners_replaces_every_login_on_a_rule_line():
    assert text.set_codeowners("/a/ @x @y\n# @z\n\n", "@me") == "/a/ @me @me\n# @z\n\n"


@pytest.mark.parametrize("bad", ["me", "@", "@a b", "@a\n@b", "@a/b/c", "@a_b", ""])
def test_set_codeowners_refuses_a_bad_handle(bad):
    with pytest.raises(ValueError):
        text.set_codeowners("/a/ @x\n", bad)


def test_set_service_owners_changes_owner_and_alert_owner_only():
    old = starter_service_yaml()
    new = text.set_service_owners(old, "@me")
    assert 'owner: "@me"\n' in new
    assert 'alert_owner: "@me"          # the repository variable' in new
    assert "@<owner>" not in new
    assert len(new.splitlines()) == len(old.splitlines())
    assert new.replace("@me", "@<owner>") == old


def test_set_service_owners_needs_both_lines():
    with pytest.raises(ValueError):
        text.set_service_owners('owner: "@<owner>"\n', "@me")


def test_set_service_owner_table_changes_the_two_cells():
    old = starter_owner_table()
    new = text.set_service_owner_table(old, "@me")
    assert "| Service owner | `owner` | `@me` |" in new
    assert "| Alert owner (the repository variable `ALERT_OWNER`) | `alert_owner` | `@me` |" in new
    assert new.replace("@me", "@<owner>") == old


def test_table_and_yaml_stay_equal_after_the_edit():
    yaml = text.set_service_owners(starter_service_yaml(), "@acme/leads")
    table = text.set_service_owner_table(starter_owner_table(), "@acme/leads")
    assert yaml.count("@acme/leads") == 2 and table.count("`@acme/leads`") == 2


def test_set_service_owner_table_needs_both_rows():
    with pytest.raises(ValueError):
        text.set_service_owner_table("| Service owner | `owner` | `@<owner>` |\n", "@me")


def test_readme_stub_has_the_parts():
    stub = text.readme_stub("luna")
    lines = stub.splitlines()
    assert lines[0] == "# luna"
    assert "Started from the factory starter." in stub
    for part in ("## Run it", "`make dev`", "`make test`", "## Work on it", "`make next`",
                 "[how we work](docs/guides/how-we-work.md)", "## Owners",
                 "[OWNERS.md](OWNERS.md)"):
        assert part in stub
    assert stub.endswith("\n")


def test_licence_all_rights_reserved():
    assert text.licence_all_rights_reserved("Acme Ltd", 2026) == \
        "Copyright 2026 Acme Ltd. All rights reserved.\n"


def test_drop_part_removes_one_word():
    # Fixed text: a project made without the production kit has no deploy word in its file.
    config = "# PRODUCT_PARTS=backend\nPRODUCT_PARTS=backend frontend deploy\nBILLING=\n"
    new = text.drop_part(config, "deploy")
    assert "\nPRODUCT_PARTS=backend frontend\n" in new
    assert len(new.splitlines()) == len(config.splitlines())
    assert text.drop_part(new, "deploy") == new


def test_drop_part_needs_the_line():
    with pytest.raises(ValueError):
        text.drop_part("A=b\n", "deploy")


def test_get_setting_reads_the_first_uncommented_line():
    # Fixed text: a new project empties the starter's board settings.
    assert text.get_setting("# BOARD_PROJECT=9\nBOARD_PROJECT=5\n", "BOARD_PROJECT") == "5"
    config = starter_config()
    assert text.get_setting(config, "BILLING") == ""
    assert text.get_setting(config, "SECOND_REVIEWER") is None
    assert text.get_setting("A=1\nA=2\n", "A") == "1"


def test_set_setting_changes_an_existing_line():
    config = starter_config()
    new = text.set_setting(config, "BILLING", "subscription")
    assert "\nBILLING=subscription\n" in new
    assert len(new.splitlines()) == len(config.splitlines())
    assert text.get_setting(new, "BILLING") == "subscription"


def test_set_setting_uncomments_below_a_commented_example():
    config = starter_config()
    new = text.set_setting(config, "SECOND_REVIEWER", "codex")
    lines = new.splitlines()
    at = lines.index("# SECOND_REVIEWER=codex")
    assert lines[at + 1] == "SECOND_REVIEWER=codex"
    assert len(lines) == len(config.splitlines()) + 1


def test_set_setting_refuses_a_key_the_file_does_not_have():
    with pytest.raises(ValueError):
        text.set_setting(starter_config(), "NO_SUCH_KEY", "x")


@pytest.mark.parametrize("value", ['a"b', "a'b", "a\nb", "a#b", "a$b"])
def test_set_setting_refuses_a_quote(value):
    with pytest.raises(ValueError):
        text.set_setting(starter_config(), "BILLING", value)


@pytest.mark.parametrize("value", ["api\x0cREQUIRED_STEPS=lint", "api\x85X=1", "api\u2028X=1",
                                   "api\u2029X=1", "api\x0bX=1", "api\x1cX=1", "a\tb"])
def test_set_setting_refuses_every_line_break_that_splitlines_knows(value):
    with pytest.raises(ValueError):
        text.set_setting(starter_config(), "BILLING", value)
