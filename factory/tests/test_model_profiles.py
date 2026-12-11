"""Model profiles and `make models`: nothing here calls a model or touches the real config."""
import shutil
from pathlib import Path

import pytest

import model_profiles as mp
import routing

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / ".factory").mkdir()
    shutil.copy(ROOT / ".factory/config.env", tmp_path / ".factory/config.env")
    (tmp_path / "factory").mkdir()
    shutil.copy(ROOT / "factory/routing.yaml", tmp_path / "factory/routing.yaml")
    shutil.copytree(ROOT / "factory/profiles", tmp_path / "factory/profiles")
    # #380: a project's config.env holds the profile set-up applied (hybrid, local); these
    # tests start from the frontier lines, as the starter's own config.env holds them.
    mp.apply(tmp_path, "frontier")
    return tmp_path


def config(root: Path) -> Path:
    return root / ".factory/config.env"


@pytest.mark.parametrize("name", mp.PROFILES)
def test_profile_loads_with_known_keys(name: str) -> None:
    values = mp.load(name, ROOT)
    assert set(values) == set(mp.KNOWN)
    assert values[mp.WHERE_KEY] in ("ci", "machine")


def test_profile_values() -> None:
    assert mp.load("frontier", ROOT)[mp.NEXT_KEY] == ""
    assert mp.load("hybrid", ROOT)[mp.NEXT_KEY] == "coding"
    local = mp.load("local", ROOT)
    got = (local["ROUTE_OPEN_WEIGHT"], local["ROUTE_T3_MODEL"], local["ROUTE_T4_MODEL"],
           local["ROUTE_FALLBACK_MODEL"], local[mp.NEXT_KEY])
    assert got == ("yes", "coding", "coding", "none", "coding")
    assert local[mp.WHERE_KEY] == "machine"


@pytest.mark.starter_only
def test_frontier_equals_todays_settings() -> None:
    # The starter's config.env holds the frontier profile's lines as they are. A project holds
    # the profile its set-up applied.
    assert mp.differences(ROOT, "frontier") == []


def test_preview_lists_every_key_apply_writes(project: Path) -> None:
    shown = {key for key, _, _ in mp.differences(project, "local")}
    assert set(mp.apply(project, "local")) - {mp.PROFILE_KEY} == shown


def test_new_profile_line_has_its_comment(project: Path) -> None:
    mp.apply(project, "local")
    lines = config(project).read_text().splitlines()
    above = lines[lines.index("MODEL_PROFILE=local") - 1]
    assert above.startswith("# ") and "model profile" in above.lower()


def test_eof_is_no(monkeypatch: pytest.MonkeyPatch) -> None:
    def eof(_q: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert mp._yes("?") is False


def test_unknown_profile_names_the_three(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert mp.main([], project, {"PROFILE": "cloud"}, lambda _q: True) == 2
    err = capsys.readouterr().err
    assert all(name in err for name in mp.PROFILES)


def test_apply_keeps_other_lines_and_converges(project: Path) -> None:
    before = config(project).read_text().splitlines(keepends=True)
    changed = mp.apply(project, "local")
    assert "ROUTE_OPEN_WEIGHT" in changed and mp.PROFILE_KEY in changed
    after = config(project).read_text().splitlines(keepends=True)
    keys = set(changed)
    kept = [line for line in before if line.partition("=")[0] not in keys]
    it = iter(after)
    assert all(line in it for line in kept)  # in order, byte for byte
    assert after[: len(before) - 1][0] == before[0]
    assert mp.differences(project, "local") == []
    assert routing.read_settings(project)  # the file still reads
    assert mp.apply(project, "local") == []


def test_no_profile_prints_table(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mp.apply(project, "hybrid")
    text = config(project).read_text().replace("ROUTE_T3_CAP_USD=0.50", "ROUTE_T3_CAP_USD=1")
    config(project).write_text(text)
    assert mp.main([], project, {}, lambda _q: True) == 0
    out = capsys.readouterr().out
    assert out.startswith("profile: hybrid")
    assert "ROUTE_T3_CAP_USD: now 1, profile 0.50" in out


def test_refused_under_claudecode(project: Path) -> None:
    before = config(project).read_text()
    assert mp.main([], project, {"PROFILE": "local", "CLAUDECODE": "1"}, lambda _q: True) == 2
    assert config(project).read_text() == before


def test_no_answer_writes_nothing(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = config(project).read_text()
    assert mp.main([], project, {"PROFILE": "local"}, lambda _q: False) == 1
    assert config(project).read_text() == before
    assert "Nothing written" in capsys.readouterr().out


def test_yes_switches_and_prints_owner_lines(project: Path,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    assert mp.main([], project, {"PROFILE": "local"}, lambda _q: True) == 0
    out = capsys.readouterr().out
    assert "gh variable delete SPEC_REVIEW_ENABLED" in out
    assert "gh variable delete DRIFT_ENABLED" in out
    assert mp.differences(project, "local") == []
    assert mp.main([], project, {"PROFILE": "frontier"}, lambda _q: True) == 0
    out = capsys.readouterr().out
    assert "gh variable set SPEC_REVIEW_ENABLED --body yes" in out and "secrets" in out


def test_make_models_names_a_where_value_that_is_none_of_the_three(project: Path, capsys) -> None:
    config(project).write_text(config(project).read_text() + "SPEC_REVIEW_WHERE=laptop\n")
    assert mp.main([], project, {}, lambda _q: True) == 1
    err = capsys.readouterr().err
    assert ", ".join(mp.WHERE_VALUES) in err and "SPEC_REVIEW_WHERE" in err
    config(project).write_text(config(project).read_text() + "SPEC_REVIEW_WHERE=off\n")
    assert mp.main([], project, {}, lambda _q: True) == 0


# --- #371: full local with a checker that leaves the machine is said ---------------------------

PUBLIC = "https://203.0.113.5/v1"


def _checker(root: Path, url: str) -> None:
    (root / ".factory/local.env").write_text(f"CHECKER_MODEL_URL={url}\n")


def test_full_local_with_a_hosted_checker_warns(project: Path,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    mp.apply(project, "local")
    _checker(project, PUBLIC)
    assert mp.leaves_line(project, {}) == mp.checker_model.LEAVES_WARNING
    assert mp.main([], project, {}, lambda _q: True) == 0       # advice: the exit is unchanged
    out = capsys.readouterr().out
    assert out.count("warning: MODEL_PROFILE is local") == 1 and PUBLIC not in out


def test_full_local_with_its_own_checker_is_quiet(project: Path) -> None:
    mp.apply(project, "local")
    _checker(project, "http://127.0.0.1:8000/v1")
    assert mp.leaves_line(project, {}) is None
    assert mp.leaves_line(project, {"CHECKER_MODEL_URL": PUBLIC}) is not None    # env first


def test_other_profiles_and_no_checker_are_quiet(project: Path) -> None:
    mp.apply(project, "frontier")
    _checker(project, PUBLIC)
    assert mp.leaves_line(project, {}) is None
    mp.apply(project, "local")
    (project / ".factory/local.env").unlink()
    assert mp.leaves_line(project, {}) is None


def test_a_chosen_line_is_listed_and_written(project: Path) -> None:
    chosen = {mp.WHERE_KEY: "machine"}
    mp.apply(project, "frontier")
    assert mp.differences(project, "frontier", chosen) == [(mp.WHERE_KEY, "ci", "machine")]
    assert mp.WHERE_KEY in mp.apply(project, "frontier", chosen)
    assert mp.where(mp._now(project)) == "machine"
