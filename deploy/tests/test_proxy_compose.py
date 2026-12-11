"""Tests for the TLS proxy project (deploy/proxy). They only render the file with
`docker compose config`; they never start a container or bind a port."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROXY = ROOT / "deploy" / "proxy"
COMPOSE = PROXY / "compose.yaml"
ENV_EXAMPLE = PROXY / "proxy.env.example"
GOOD = {"APP_NAME": "demo", "SITE_ADDRESS": "app.example.test"}
NO_DOCKER = "docker not installed: Compose not rendered"
HANDS_OFF = {8000, 3000, 3001, 4000, 4010, 3333, 9090, 9100}


def render(env=None, fmt="json"):
    if shutil.which("docker") is None:
        pytest.skip(NO_DOCKER)
    full = {k: v for k, v in os.environ.items()
            if k not in ("APP_NAME", "SITE_ADDRESS", "TLS_ISSUER", "PROXY_HTTP_PORT",
                         "PROXY_HTTPS_PORT")}
    full.update(GOOD if env is None else env)
    return subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), "config", "--format", fmt],
        capture_output=True, text=True, env=full, timeout=60)


def test_render_skips_with_a_reason_when_docker_is_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(pytest.skip.Exception, match="docker not installed: Compose not rendered"):
        render()


def config(env=None):
    result = render(env)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def caddyfile():
    return next(iter(config()["configs"].values()))["content"]


def caddy_text():
    """What Caddy reads: the inline content of compose.yaml with each `$$` turned into one `$`
    (Compose does that when it writes the file). `config` prints `$$` again, so read the source."""
    cfg = yaml_free_content()
    return cfg.replace("$$", "$")


def yaml_free_content():
    text = COMPOSE.read_text()
    block = text[text.index("    content: |\n") + len("    content: |\n"):]
    return "\n".join(line[6:] for line in block.splitlines())


def test_caddyfile_keeps_its_own_variables():
    raw = yaml_free_content()
    text = caddy_text()
    assert "issuer {$TLS_ISSUER}" in text
    assert "{$SITE_ADDRESS} {" in text
    # every dollar sign in the source is doubled, so Compose reads none of them
    assert not re.search(r"(?<!\$)\$(?!\$)", raw)
    # and `config` still carries the same text (printed doubled)
    assert config()["configs"]["caddyfile"]["content"].replace("$$", "$").strip() == text.strip()


def test_proxy_needs_site_address_and_app_name():
    for missing in ("SITE_ADDRESS", "APP_NAME"):
        env = {k: v for k, v in GOOD.items() if k != missing}
        result = render(env)
        assert result.returncode != 0
        assert missing in result.stderr


def test_proxy_joins_only_the_app_network():
    cfg = config()
    assert list(cfg["services"]["proxy"]["networks"]) == ["app"]
    assert list(cfg["networks"]) == ["app"]
    assert cfg["networks"]["app"]["external"] is True
    assert cfg["networks"]["app"]["name"] == "demo_default"
    assert cfg["volumes"]["proxy-data"]["name"] == "demo-proxy-data"
    assert cfg["services"]["proxy"]["restart"] == "unless-stopped"
    assert cfg["services"]["proxy"]["mem_limit"] in (256 * 1024 * 1024, "256m", "268435456")
    log = cfg["services"]["proxy"]["logging"]
    assert log["driver"] == "json-file"
    assert log["options"] == {"max-size": "10m", "max-file": "3"}


def test_proxy_has_no_access_log():
    text = caddyfile()
    # the only `log` is the global one (the error log); the site block has none
    site = text[text.index("{$$SITE_ADDRESS}"):]
    assert not re.search(r"^\s*log\b", site, re.M)
    assert "access_log" not in text
    assert "reverse_proxy frontend:3000" in text


def test_proxy_refuses_the_alert_route():
    assert "respond /api/ops/alerts* 404" in caddyfile()


def test_proxy_sends_hsts():
    text = caddyfile()
    assert "Strict-Transport-Security" in text
    assert "max-age=31536000" in text
    assert re.search(r"-Server\b", text)


def test_tls_issuer_closed_list():
    # Compose cannot check a value against a list, so the list is closed by Caddy itself:
    # any other value names a module Caddy does not have and it refuses to start
    # ("module not registered"). The README says so and how to see the error.
    assert "TLS_ISSUER: ${TLS_ISSUER:-acme}" in COMPOSE.read_text()
    readme = (PROXY / "README.md").read_text()
    assert "`acme`" in readme and "`internal`" in readme
    assert "logs proxy" in readme and "only `acme` or `internal`" in readme
    internal = config({**GOOD, "TLS_ISSUER": "internal"})
    assert internal["services"]["proxy"]["environment"]["TLS_ISSUER"] == "internal"
    assert config()["services"]["proxy"]["environment"]["TLS_ISSUER"] == "acme"


def test_error_log_drops_the_request():
    text = caddy_text()
    assert re.search(r"format filter \{\s+wrap json\s+fields \{\s+request delete", text)


def test_proxy_image_pinned_and_in_tools_yaml():
    image = config()["services"]["proxy"]["image"]
    m = re.fullmatch(r"caddy@sha256:([0-9a-f]{64})", image)
    assert m, image
    tools = (ROOT / "factory" / "tools.yaml").read_text()
    assert image in tools
    block = tools[tools.index("name: caddy"):]
    block = block.split("\n- name:")[0]
    assert "added_in_phase: 8" in block and "licence: Apache-2.0" in block


def test_no_side_file_mounted():
    cfg = config()
    assert not [p for p in PROXY.iterdir() if p.name in ("Caddyfile",)]
    for vol in cfg["services"]["proxy"].get("volumes", []):
        assert vol.get("type") != "bind"


def test_no_hands_off_port():
    text = COMPOSE.read_text() + ENV_EXAMPLE.read_text()
    for port in HANDS_OFF:
        assert not re.search(rf"\b{port}\b", text.replace("frontend:3000", "")), port
    ports = config()["services"]["proxy"]["ports"]
    assert {p["target"] for p in ports} == {80, 443}
    names = ENV_EXAMPLE.read_text()
    for name in ("APP_NAME", "SITE_ADDRESS", "TLS_ISSUER", "PROXY_HTTP_PORT", "PROXY_HTTPS_PORT"):
        assert re.search(rf"^#?\s*{name}=", names, re.M)
    assert "@" not in names
