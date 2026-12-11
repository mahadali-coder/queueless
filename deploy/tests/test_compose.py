"""Tests for the app's Compose file and its two images (deploy/compose.yaml, deploy/*.Dockerfile).
They only render the file with `docker compose config`; they never start a container, build an
image or bind a port."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
COMPOSE = DEPLOY / "compose.yaml"
DOCKERFILES = (DEPLOY / "backend.Dockerfile", DEPLOY / "frontend.Dockerfile")
SETTINGS = ("APP_NAME", "APP_TAG", "APP_VOLUME", "APP_ENV_FILE", "APP_PORT", "APP_BIND")
GOOD = {"APP_NAME": "demo", "APP_TAG": "0123456789ab", "APP_VOLUME": "demo-test-data",
        "APP_ENV_FILE": "/dev/null"}
NO_DOCKER = "docker not installed: Compose not rendered"
HANDS_OFF = {8000, 3000, 3001, 4000, 4010, 3333, 9090, 9100}


def render(env=None):
    if shutil.which("docker") is None:
        pytest.skip(NO_DOCKER)
    full = {k: v for k, v in os.environ.items() if k not in SETTINGS}
    full.update(GOOD if env is None else env)
    return subprocess.run(
        ["docker", "compose", "-p", "demo-test", "-f", str(COMPOSE), "config", "--format",
         "json"], capture_output=True, text=True, env=full, timeout=60)


def test_render_skips_with_a_reason_when_docker_is_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(pytest.skip.Exception, match="docker not installed: Compose not rendered"):
        render()


def config(env=None):
    result = render(env)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_images_tagged_and_named_by_settings():
    services = config()["services"]
    assert set(services) == {"backend", "frontend"}
    assert services["backend"]["image"] == "demo/backend:0123456789ab"
    assert services["frontend"]["image"] == "demo/frontend:0123456789ab"
    assert services["backend"]["build"]["dockerfile"] == "deploy/backend.Dockerfile"
    assert services["frontend"]["build"]["dockerfile"] == "deploy/frontend.Dockerfile"
    assert Path(services["backend"]["build"]["context"]) == ROOT
    backend = services["backend"]["environment"]
    assert backend == {"DATABASE_PATH": "/data/app.db", "APP_ENV": "production",
                       "RELEASE": "0123456789ab", "OTEL_SERVICE_NAME": "demo"}
    assert services["frontend"]["environment"] == {"API_URL": "http://backend:8020"}
    assert services["frontend"]["build"]["args"] == {"API_URL": "http://backend:8020"}
    assert services["frontend"]["depends_on"]["backend"]["condition"] == "service_healthy"
    assert not re.search(r"^name:", COMPOSE.read_text(), re.M)   # always run with -p
    for name in ("APP_NAME", "APP_TAG", "APP_ENV_FILE"):
        result = render({k: v for k, v in GOOD.items() if k != name})
        assert result.returncode != 0 and name in result.stderr, name


def test_volume_has_no_default():
    cfg = config()
    assert cfg["volumes"]["data"]["name"] == "demo-test-data"
    mounts = cfg["services"]["backend"]["volumes"]
    assert [(m["source"], m["target"]) for m in mounts] == [("data", "/data")]
    assert "volumes" not in cfg["services"]["frontend"]
    result = render({k: v for k, v in GOOD.items() if k != "APP_VOLUME"})
    assert result.returncode != 0
    assert "APP_VOLUME must name the copy's volume" in result.stderr


def test_production_binds_loopback_by_default():
    (port,) = config()["services"]["frontend"]["ports"]
    assert (port["host_ip"], port["published"], port["target"]) == ("127.0.0.1", "3040", 3000)
    (port,) = config({**GOOD, "APP_PORT": "3041"})["services"]["frontend"]["ports"]
    assert (port["host_ip"], port["published"]) == ("127.0.0.1", "3041")
    (port,) = config({**GOOD, "APP_BIND": "0.0.0.0"})["services"]["frontend"]["ports"]
    assert port["host_ip"] == "0.0.0.0"


def test_logging_rotated_on_every_service():
    for name, service in config()["services"].items():
        assert service["logging"] == {"driver": "json-file",
                                      "options": {"max-size": "10m", "max-file": "3"}}, name
        assert service["restart"] == "unless-stopped", name


def test_backend_not_published():
    assert "ports" not in config()["services"]["backend"]


def test_no_hands_off_port():
    for service in config()["services"].values():
        for port in service.get("ports", []):
            assert int(port["published"]) not in HANDS_OFF
    # The frontend listens on 3000 inside its own container only; that is never published.
    text = COMPOSE.read_text().replace(":3000\"", "\"")
    text += "".join(path.read_text().replace("--port\", \"3000", "")
                    .replace("EXPOSE 3000", "") for path in DOCKERFILES)
    for port in HANDS_OFF:
        assert not re.search(rf"(?<![\d.]){port}(?!\d)", text), port


def base_images():
    found = []
    for path in DOCKERFILES:
        found += re.findall(r"^FROM\s+(\S+)", path.read_text(), re.M)
    return found


def test_dockerfiles_pinned_by_digest_and_in_tools_yaml():
    tools = (ROOT / "factory" / "tools.yaml").read_text()
    images = base_images()
    assert len(images) == 4
    for image in images:
        assert re.fullmatch(r"[a-z0-9./-]+:[\w.-]+@sha256:[0-9a-f]{64}", image), image
        bare = image.split(":", 1)[0] + "@" + image.split("@", 1)[1]
        (block,) = [block for block in tools.split("\n- name: ") if bare in block] or [""]
        assert "verify: \"docker image inspect --format " in block, image
        assert "kind: service" in block and "needed: optional" in block, image
        assert f"docker pull {image}" in block, image


def test_frontend_image_installs_the_pnpm_of_package_json_without_corepack():
    """Issue #412: Node 25 and later ship no corepack, so the image installs the exact pnpm of
    `packageManager` with npm."""
    package = json.loads((ROOT / "frontend" / "package.json").read_text())
    pnpm = package["packageManager"].removeprefix("pnpm@")
    text = (DEPLOY / "frontend.Dockerfile").read_text()
    assert not re.search(r"^(RUN|ENV).*corepack", text, re.M | re.I)
    assert re.findall(r"^RUN npm install --global (\S+)", text, re.M) == [f"pnpm@{pnpm}"]


def test_images_run_as_non_root():
    for path in DOCKERFILES:
        text = path.read_text()
        users = re.findall(r"^USER\s+(\S+)", text, re.M)
        assert users == ["app"], path.name
        assert "useradd --system --uid 10001" in text, path.name
        last_stage = text[text.rindex("\nFROM "):]
        assert "USER app" in last_stage, path.name


def test_backend_has_no_access_log():
    text = DOCKERFILES[0].read_text()
    (cmd,) = re.findall(r"^CMD\s+(\[.*\])$", text, re.M)
    words = json.loads(cmd)
    assert words[:2] == ["uvicorn", "app.main:app"]
    assert "--no-access-log" in words and words[words.index("--port") + 1] == "8020"
    assert not config()["services"]["backend"].get("command")   # the image's own CMD
    assert re.search(r"^HEALTHCHECK --interval=5s .*--retries=3", text, re.M)
    assert "http://127.0.0.1:8020/health/live" in text
