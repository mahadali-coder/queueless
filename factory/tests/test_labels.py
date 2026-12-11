import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "factory" / "scripts" / "labels.sh"
LABELS = ["ready-for-factory", "blocked", "from-production", "from-monitor", "from-drift",
          "risk-low", "risk-medium", "risk-high", "routine", "judgment", "spec-first",
          "spec-approved", "in-factory", "needs-person", "factory-hold", "review:none",
          "review:style", "review:defect"]
CONFIGS = [ROOT / ".factory" / "config.env", ROOT / "factory" / "install-templates" / "config.env"]


def run_with_fake_gh(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.txt"
    fake = bin_dir / "gh"
    fake.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\n')
    fake.chmod(0o755)
    done = subprocess.run(["/bin/sh", str(SCRIPT)], env={"PATH": str(bin_dir)},
                          capture_output=True, text=True)
    return done, calls.read_text().splitlines()


def test_labels_sh_has_package_a_and_phase_9_labels(tmp_path):
    done, lines = run_with_fake_gh(tmp_path)
    assert done.returncode == 0
    names = [line.split()[2] for line in lines]
    for name in ("spec-first", "spec-approved", "in-factory", "needs-person", "factory-hold",
                 "review:none", "review:style", "review:defect"):
        assert name in names
    spec_first = next(line for line in lines if line.split()[2] == "spec-first")
    assert "No effect: every issue gets a spec step first" in spec_first
    spec_approved = next(line for line in lines if line.split()[2] == "spec-approved")
    assert "An approver accepted the spec comment" in spec_approved


def test_label_count_line_matches(tmp_path):
    done, lines = run_with_fake_gh(tmp_path)
    assert done.returncode == 0
    assert f"{len(lines)} labels are ready." in done.stdout
    assert len(lines) == len(LABELS)


def test_config_has_queue_settings():
    for path in CONFIGS:
        text = path.read_text()
        settings = dict(line.split("=", 1) for line in text.splitlines()
                        if line and not line.startswith("#") and "=" in line)
        assert "QUEUE_APPROVERS" in settings, path
        assert settings.get("QUEUE_RISKS") == "risk-low risk-medium", path
        before = text.split("QUEUE_APPROVERS=")[0].splitlines()
        assert "shared by make next and the queue (level B)" in "\n".join(before[-3:]), path


def test_creates_the_labels(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.txt"
    fake = bin_dir / "gh"
    fake.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\n')
    fake.chmod(0o755)

    done = subprocess.run(["/bin/sh", str(SCRIPT)], env={"PATH": str(bin_dir)},
                          capture_output=True, text=True)

    assert done.returncode == 0
    lines = calls.read_text().splitlines()
    assert [line.split()[2] for line in lines] == LABELS
    assert all(line.startswith("label create ") and line.endswith("--force") for line in lines)
    assert f"{len(LABELS)} labels are ready." in done.stdout


def test_says_clearly_when_gh_is_missing(tmp_path):
    empty = tmp_path / "bin"
    empty.mkdir()
    done = subprocess.run(["/bin/sh", str(SCRIPT)], env={"PATH": str(empty)},
                          capture_output=True, text=True)
    assert done.returncode == 1
    assert "gh is not installed" in done.stdout


def test_stops_when_gh_fails(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gh"
    fake.write_text("#!/bin/sh\necho 'not logged in' >&2\nexit 4\n")
    fake.chmod(0o755)
    done = subprocess.run(["/bin/sh", str(SCRIPT)], env={"PATH": str(bin_dir)},
                          capture_output=True, text=True)
    assert done.returncode == 1
    assert "labels are ready" not in done.stdout


def test_the_judgment_label_says_make_next_takes_it(tmp_path):
    # Issue #414: a judgment issue goes through make next; its spec is read closely.
    done, lines = run_with_fake_gh(tmp_path)
    assert done.returncode == 0
    judgment = next(line for line in lines if line.split()[2] == "judgment")
    assert "read its spec closely before spec-approved" in judgment
    assert "reviews each step" not in judgment
