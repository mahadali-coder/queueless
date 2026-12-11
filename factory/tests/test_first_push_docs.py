from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "guides" / "installing-into-a-repo.md"
HINT = ("in a new repository, push the default branch first", "(see the install guide)")


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def test_the_guide_says_to_push_the_default_branch_before_the_hook_is_set():
    text = read("docs", "guides", "installing-into-a-repo.md")
    push = text.index("push the default branch to the remote")
    hook = text.index("git config core.hooksPath .githooks")
    assert push < hook
    assert "origin/main" in text[push - 300:hook]
    assert "pre-push hook" in text[push - 300:hook]


def test_the_missing_base_messages_point_at_the_first_push():
    for name in ("check.py", "changelog_check.py", "validate.py"):
        text = read("factory", "scripts", name)
        assert "Run: git fetch origin" in text
        assert all(part in text for part in HINT), name
