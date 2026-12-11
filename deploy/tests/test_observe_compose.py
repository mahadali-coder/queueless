"""Tests for the OpenObserve project (deploy/observe/compose.yaml), its settings files, its
README and the observability guide. Compose is only rendered with `docker compose config`;
nothing is started and no port is bound. Every value is made up.

There is no collector: the app sends to OpenObserve itself (the guide gives the reasons to add
one), so there is one service and no collector test.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OBSERVE = ROOT / "deploy" / "observe"
COMPOSE = OBSERVE / "compose.yaml"
README = OBSERVE / "README.md"
GUIDE = ROOT / "docs" / "guides" / "observability.md"
HANDS_OFF = {8000, 3000, 3001, 4000, 4010, 3333, 9090, 9100}
IMAGE = ("public.ecr.aws/zinclabs/openobserve:v1.1.0@sha256:e4d0022fde1d51c15a7ec845f53d5aa6"
         "9ecec5ad636f77d57cffd50c98a02ed7")
# The memory cache, the disk cache and the free disk below which ingest stops, in MB.
SIZES = ("ZO_MEMORY_CACHE_MAX_SIZE", "ZO_DISK_CACHE_MAX_SIZE",
         "ZO_DISK_CIRCUIT_BREAKER_THRESHOLD")
NEEDED = ("ZO_ROOT_USER_EMAIL", "ZO_ROOT_USER_PASSWORD", "OBSERVE_APP_NETWORK",
          "OBSERVE_VOLUME", *SIZES)
GOOD = {
    "ZO_ROOT_USER_EMAIL": "root@example.test",
    "ZO_ROOT_USER_PASSWORD": "Made-up-Root-pass-1",
    "OBSERVE_APP_NETWORK": "demo_default",
    "OBSERVE_VOLUME": "demo-observe-data",
    "ZO_MEMORY_CACHE_MAX_SIZE": "256",
    "ZO_DISK_CACHE_MAX_SIZE": "512",
    "ZO_DISK_CIRCUIT_BREAKER_THRESHOLD": "5120",
}
NO_DOCKER = "docker not installed: Compose not rendered"


def render(env=None):
    if shutil.which("docker") is None:
        pytest.skip(NO_DOCKER)
    full = {k: v for k, v in os.environ.items()
            if k not in (*NEEDED, "OBSERVE_PORT", "COMPOSE_PROJECT_NAME")}
    full.update(GOOD if env is None else env)
    return subprocess.run(
        ["docker", "compose", "-p", "demo-observe", "-f", str(COMPOSE), "config",
         "--format", "json"],
        capture_output=True, text=True, env=full, timeout=60)


def config(env=None):
    result = render(env)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def service(env=None):
    return config(env)["services"]["openobserve"]


def test_render_skips_with_a_reason_when_docker_is_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(pytest.skip.Exception, match=NO_DOCKER):
        render()


def test_one_service_and_no_collector():
    assert list(config()["services"]) == ["openobserve"]
    assert not [p for p in OBSERVE.iterdir() if "collector" in p.name]


def test_observe_port_is_loopback_and_defaults_to_5080():
    text = COMPOSE.read_text()
    ports = re.findall(r"^\s*- \"(.*:5080)\"$", text, re.M)
    assert ports == ["127.0.0.1:${OBSERVE_PORT:-5080}:5080"]
    assert "expose" not in text
    (port,) = service()["ports"]
    assert (port["host_ip"], port["published"], port["target"]) == ("127.0.0.1", "5080", 5080)
    (port,) = service({**GOOD, "OBSERVE_PORT": "5081"})["ports"]
    assert (port["host_ip"], port["published"]) == ("127.0.0.1", "5081")
    # An empty value (as in observe.env.example) is the default too.
    (port,) = service({**GOOD, "OBSERVE_PORT": ""})["ports"]
    assert port["published"] == "5080"


def test_no_default_password():
    env = service()["environment"]
    assert sorted(k for k in env if k.startswith("ZO_ROOT_")) == [
        "ZO_ROOT_USER_EMAIL", "ZO_ROOT_USER_PASSWORD"]
    text = COMPOSE.read_text()
    for key in ("ZO_ROOT_USER_EMAIL", "ZO_ROOT_USER_PASSWORD", *SIZES):
        assert re.search(rf"{key}: \$\{{{key}:\?[^}}]+\}}", text), key
    for missing in NEEDED:
        result = render({k: v for k, v in GOOD.items() if k != missing})
        assert result.returncode != 0, missing
        assert missing in result.stderr, missing
        assert GOOD["ZO_ROOT_USER_PASSWORD"] not in result.stderr + result.stdout
    assert env["ZO_DISK_CIRCUIT_BREAKER_ENABLED"] == "true"


def test_app_network_has_no_default():
    assert "${OBSERVE_APP_NETWORK:?" in COMPOSE.read_text()
    result = render({k: v for k, v in GOOD.items() if k != "OBSERVE_APP_NETWORK"})
    assert result.returncode != 0 and "OBSERVE_APP_NETWORK" in result.stderr
    cfg = config()
    assert list(cfg["networks"]) == ["app"]
    assert cfg["networks"]["app"]["name"] == "demo_default"
    assert cfg["networks"]["app"]["external"] is True
    assert cfg["services"]["openobserve"]["networks"] == {"app": {"aliases": ["openobserve"]}}
    assert "network_mode" not in cfg["services"]["openobserve"]


def test_telemetry_off_retention_limits_logging():
    svc = service()
    env = svc["environment"]
    assert env["ZO_TELEMETRY"] == "false"
    assert env["ZO_COMPACT_DATA_RETENTION_DAYS"] == "30"
    assert env["ZO_DATA_DIR"] == "/data"
    assert svc["mem_limit"] in ("1073741824", 1073741824, "1g")
    assert svc["restart"] == "unless-stopped"
    assert svc["logging"] == {"driver": "json-file",
                              "options": {"max-size": "10m", "max-file": "3"}}
    text = COMPOSE.read_text()
    assert 'ZO_TELEMETRY: "false"' in text and 'ZO_COMPACT_DATA_RETENTION_DAYS: "30"' in text


def test_volume_is_named_by_its_setting_and_nothing_is_bind_mounted():
    cfg = config()
    assert cfg["volumes"] == {"observe-data": {"name": "demo-observe-data"}}
    (volume,) = cfg["services"]["openobserve"]["volumes"]
    assert (volume["type"], volume["source"], volume["target"]) == (
        "volume", "observe-data", "/data")
    assert "${OBSERVE_VOLUME:?" in COMPOSE.read_text()


def test_image_pinned_by_digest_and_in_tools_yaml():
    assert service()["image"] == IMAGE
    digest = IMAGE.split("@")[1]
    tools = (ROOT / "factory" / "tools.yaml").read_text()
    block = tools[tools.index("- name: openobserve"):].split("\n- name:")[0]
    assert "kind: service" in block and 'version: "1.1.0"' in block
    assert "version_rule: exact" in block and "needed: optional" in block
    assert "added_in_phase: 8" in block and "licence: AGPL-3.0-only" in block
    assert block.count(digest) == 3  # verify, and the install of each platform


def test_no_hands_off_port():
    for path in (COMPOSE, OBSERVE / "observe.env.example", OBSERVE / "apply.py",
                 OBSERVE / "query.py", README):
        text = path.read_text().replace("backend:8020", "")
        for port in HANDS_OFF:
            assert not re.search(rf"(?<![\d.]){port}(?!\d)", text), (path.name, port)


def env_names(name):
    lines = [line for line in (OBSERVE / name).read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    assert all(line.endswith("=") and line.count("=") == 1 for line in lines), name
    return {line[:-1] for line in lines}


def test_env_examples_hold_names_only():
    assert env_names("observe.env.example") == {
        *NEEDED, "OBSERVE_PORT", "OBSERVE_INGEST_USER", "OBSERVE_INGEST_PASSWORD",
        "OBSERVE_ALERT_TOKEN"}
    assert env_names("reader.env.example") == {"OBSERVE_READER_USER", "OBSERVE_READER_PASSWORD"}


def test_readme_gives_the_owner_commands():
    text = README.read_text()
    for needed in (
        "ssh -L 5080:127.0.0.1:5080 <your host>",
        "http://localhost:5080",
        "OpenObserve's data is not backed up; rebuild with `up -d` and `apply.py`",
        "docker compose --env-file ~/.config/<service>-observe/observe.env -p <service>-observe",
        'apply.py" --env ~/.config/<service>-observe/observe.env',
        "--service <service> --stream app",
        "editor ~/.config/<service>-observe/observe.env",
        "docker stop",
        "Leave `OBSERVE_INGEST_PASSWORD` empty",
    ):
        assert needed in text, needed
    assert "down -v" not in text.replace("Never `down -v`", "")


def test_readme_counts_rows_in_the_web_page():
    text = README.read_text()
    section = text[text.index("## Counting rows"):].split("\n## ")[0]
    assert "web page" in section
    assert "query.py" in section and "refuses" in section


def test_guide_first_lines_say_watch_needed():
    lines = [line for line in GUIDE.read_text().splitlines() if line.strip()]
    assert lines[0].startswith("# ")
    assert lines[1] == ("Alerts become GitHub issues only while the watch is on "
                        "(`deploy/watch/README.md`). With the watch off, look in OpenObserve "
                        "yourself.")


def test_guide_covers_what_the_plan_names():
    text = GUIDE.read_text()
    for needed in ("## What is sent", "## What is never sent", "ssh -L 5080:127.0.0.1:5080",
                   "## When to add a collector", "object storage", "backup",
                   "## Turning it off", 'observe: "off"', "OTEL_EXPORTER_OTLP_ENDPOINT="):
        assert needed in text, needed
    section = text[text.index("## When to add a collector"):].split("\n## ")[0]
    assert len(re.findall(r"^\d\. ", section, re.M)) == 4
    readme = (ROOT / "docs" / "README.md").read_text()
    assert "guides/observability.md" in readme


RULE = "a lowercase letter, an uppercase letter, a digit and a special character"


def test_alerts_may_reach_the_app_on_the_private_network():
    # OpenObserve v1.1.0 refuses a webhook to a private address unless its SSRF checks are
    # off, and the app is only on its own private network. The README and the guide say what
    # that costs.
    assert service()["environment"]["ZO_SKIP_SSRF_CHECKS"] == "true"
    assert 'ZO_SKIP_SSRF_CHECKS: "true"' in COMPOSE.read_text()
    readme = README.read_text()
    assert "ZO_SKIP_SSRF_CHECKS" in readme and "private address" in readme
    assert "do not add other destinations" in readme
    guide = GUIDE.read_text()
    assert "ZO_SKIP_SSRF_CHECKS" in guide and "private address" in guide


def test_readme_names_the_root_password_rule():
    # OpenObserve stops at start when the root password lacks one of these.
    for text in (README.read_text(), (OBSERVE / "observe.env.example").read_text()):
        # Comment markers at line starts are not words; join the lines as one text.
        flat = " ".join(line.lstrip("# ").strip() for line in text.splitlines())
        assert RULE in flat
        assert "`-` or `_`" in flat or "- or _" in flat


def test_kit_readme_names_the_observe_project():
    text = (ROOT / "deploy" / "README.md").read_text()
    assert "will be a fourth" not in text
    assert "is a fourth" in text and "(observe/README.md)" in text
