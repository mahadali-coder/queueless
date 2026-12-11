"""The tests switch off git's background maintenance (issue #386, conftest.py)."""
import subprocess

from conftest import no_background_git_work


def test_the_settings_are_added_to_an_empty_environment():
    environ: dict[str, str] = {}
    no_background_git_work(environ)
    assert environ == {"GIT_CONFIG_COUNT": "2",
                       "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
                       "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"}


def test_settings_the_machine_hands_over_are_kept():
    environ = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.name",
               "GIT_CONFIG_VALUE_0": "A Person"}
    no_background_git_work(environ)
    assert environ["GIT_CONFIG_KEY_0"] == "user.name" and environ["GIT_CONFIG_COUNT"] == "3"
    assert environ["GIT_CONFIG_KEY_1"] == "maintenance.auto"
    assert environ["GIT_CONFIG_KEY_2"] == "gc.auto"


def test_a_second_call_adds_nothing():
    environ: dict[str, str] = {}
    no_background_git_work(environ)
    first = dict(environ)
    no_background_git_work(environ)
    assert environ == first


def test_a_count_that_is_no_number_starts_again():
    environ = {"GIT_CONFIG_COUNT": "many"}
    no_background_git_work(environ)
    assert environ["GIT_CONFIG_COUNT"] == "2"


def test_the_install_helpers_git_keeps_the_settings_though_it_drops_git_variables(tmp_path):
    # install_helpers.git() drops every GIT_* variable, so it names the settings itself.
    import install_helpers
    assert install_helpers.git(tmp_path, "config", "--get", "maintenance.auto").strip() == "false"
    assert install_helpers.git(tmp_path, "config", "--get", "gc.auto").strip() == "0"


def test_git_reads_the_setting_in_every_test(tmp_path):
    done = subprocess.run(["git", "config", "--get", "maintenance.auto"], cwd=tmp_path,
                          capture_output=True, text=True, check=False)
    assert done.stdout.strip() == "false"
