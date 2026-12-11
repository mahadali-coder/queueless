"""The drill's notes (#249): the docs say what a person needs to know."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_observe_readme_says_first_install_no_data_is_false():
    text = read("deploy/observe/README.md")
    assert re.search(r"first install.{0,300}`?observe:no-data`?.{0,300}(false|clears)", text,
                     re.S | re.I)


def test_docs_run_watch_read_only_as_a_module():
    assert "python3 -m deploy.watch.watch_read" in read("deploy/watch/README.md")
    for path in list((ROOT / "docs").rglob("*.md")) + list((ROOT / "deploy").rglob("*.md")):
        plain = r"python3?\s+(\./)?deploy/watch/watch_read\.py"
        assert not re.search(plain, path.read_text(encoding="utf-8")), path


def test_watch_readme_says_app_url_is_the_frontend():
    text = read("deploy/watch/README.md")
    feedback = next(line for line in text.splitlines() if line.startswith("The app's address is"))
    assert "`APP_FEEDBACK_URL`" in feedback and "frontend's address" in feedback
    assert "`/api/...`" in feedback
    by_hand = next(line for line in text.splitlines() if line.startswith("`APP_URL` is only"))
    assert "frontend's" in by_hand and "The workflow does not set it." in by_hand


def test_the_workflow_does_not_set_app_url():
    # The README says only a run by hand sets APP_URL; keep that true.
    assert "APP_URL" not in read(".github/workflows/watch.yml").replace("APP_FEEDBACK_URL", "")
