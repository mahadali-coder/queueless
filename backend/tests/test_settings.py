from pathlib import Path

import pytest

from app.core.settings import Settings, SettingsError, load_settings

SOURCE = Path(__file__).resolve().parents[1] / "src" / "app"


TOP = Path(__file__).resolve().parents[2]


# spec: PLAT-4
def test_defaults() -> None:
    assert load_settings({}) == Settings(
        app_env="dev", log_level="INFO", database_path=str(TOP / "data" / "app.db"), release="",
        cookie_secure=True, feedback_read_token="", observe_alert_token="",
    )


def test_the_two_tokens_are_separate_settings() -> None:
    settings = load_settings({"FEEDBACK_READ_TOKEN": "one", "OBSERVE_ALERT_TOKEN": "two"})
    assert (settings.feedback_read_token, settings.observe_alert_token) == ("one", "two")


# spec: PLAT-7
def test_settings_database_path_and_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    relative = load_settings({"DATABASE_PATH": "var/x.db", "RELEASE": "0123456789ab"})
    assert relative.database_path == str(TOP / "var" / "x.db")
    assert relative.release == "0123456789ab"
    absolute = tmp_path / "y.db"
    assert load_settings({"DATABASE_PATH": str(absolute)}).database_path == str(absolute)
    assert load_settings({"DATABASE_PATH": ""}).database_path == str(TOP / "data" / "app.db")


def test_values_come_from_the_environment() -> None:
    assert load_settings({"APP_ENV": "prod", "LOG_LEVEL": "warning"}).log_level == "WARNING"


# spec: PLAT-5
def test_a_bad_log_level_names_the_setting() -> None:
    with pytest.raises(SettingsError, match="LOG_LEVEL"):
        load_settings({"LOG_LEVEL": "loud"})


# spec: PLAT-6
def test_no_other_file_reads_the_environment() -> None:
    others = [path for path in SOURCE.rglob("*.py") if path != SOURCE / "core" / "settings.py"]
    assert others
    for path in others:
        text = path.read_text(encoding="utf-8")
        assert "os.environ" not in text and "getenv" not in text, path.name


def test_without_a_mapping_the_settings_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    assert load_settings().app_env == "test"


# spec: PLAT-4
def test_cookie_secure_default_true() -> None:
    assert load_settings({}).cookie_secure is True
    assert load_settings({"COOKIE_SECURE": ""}).cookie_secure is True


# spec: PLAT-5
def test_cookie_secure_false_refused_in_production() -> None:
    message = "COOKIE_SECURE must be true when APP_ENV is production"
    with pytest.raises(SettingsError, match=message):
        load_settings({"APP_ENV": "production", "COOKIE_SECURE": "false"})


def test_cookie_secure_false_allowed_in_dev() -> None:
    assert load_settings({"COOKIE_SECURE": "false"}).cookie_secure is False
    assert load_settings({"APP_ENV": "production", "COOKIE_SECURE": "true"}).cookie_secure is True


# spec: PLAT-5
def test_cookie_secure_bad_value() -> None:
    with pytest.raises(SettingsError, match="COOKIE_SECURE.*'yes'"):
        load_settings({"COOKIE_SECURE": "yes"})


def _read_env_file(path: Path) -> dict[str, str]:
    """The KEY=VALUE lines of an env file, as the Compose env_file reader sees them."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


# spec: PLAT-4
def test_an_empty_log_level_means_the_default() -> None:
    assert load_settings({"LOG_LEVEL": ""}).log_level == "INFO"
    assert load_settings({"LOG_LEVEL": "  "}).log_level == "INFO"


# spec: PLAT-8
def test_a_copy_of_env_example_starts_the_backend(tmp_path: Path) -> None:
    copy = tmp_path / "app.env"
    copy.write_text((TOP / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    values = _read_env_file(copy)
    assert "LOG_LEVEL" in values
    assert load_settings(values).log_level == "INFO"


# spec: PLAT-8
def test_env_example_log_level_is_the_default() -> None:
    values = _read_env_file(TOP / ".env.example")
    assert values["LOG_LEVEL"] == load_settings({}).log_level
