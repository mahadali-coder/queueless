from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_local_models_guide_says_how_to_check_a_licence():
    guide = (ROOT / "docs" / "guides" / "local-models.md").read_text(encoding="utf-8")
    assert "## How to check a local model's licence" in guide
    section = guide.split("## How to check a local model's licence", 1)[1].split("\n## ", 1)[0]
    for step in ("1. **Find the base model.**", "2. **Read its licence.**",
                 "3. **Note the use limits.**", "4. **Record it.**"):
        assert step in section
    assert "Hugging Face" in section
    assert "offering the starter to customers" in section
    assert "not verified" in section
