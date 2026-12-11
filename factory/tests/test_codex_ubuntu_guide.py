"""docs/guides/ai-tool-setup.md: Codex on Ubuntu 24.04 needs bubblewrap and AppArmor (issue 106)."""
from pathlib import Path

GUIDE = Path(__file__).resolve().parents[2] / "docs" / "guides" / "ai-tool-setup.md"


def test_the_guide_has_the_codex_ubuntu_steps():
    text = GUIDE.read_text(encoding="utf-8")
    part = text.split("\n### Codex on Ubuntu 24.04\n", 1)[1].split("\n## ", 1)[0]
    for words in (
        "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted",
        "sudo apt install bubblewrap apparmor-profiles apparmor-utils",
        "sudo install -m 0644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict"
        " /etc/apparmor.d/bwrap-userns-restrict",
        "sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict",
        "codex sandbox -P :workspace -C \"$(mktemp -d)\" -- /bin/sh -lc 'echo ok'",
        "kernel.apparmor_restrict_unprivileged_userns=0",
    ):
        assert words in part, words
