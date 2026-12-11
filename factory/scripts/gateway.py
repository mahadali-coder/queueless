"""make gateway, make gateway-down, make gateway-check: the factory's own gateway.

The gateway (LiteLLM, in Docker) lets Claude Code and Codex use the two local models of
.factory/local.env. It listens on 127.0.0.1 only. `up` writes four files into .factory/gateway/
(never committed): the gateway's config (the models and their addresses, no key), its key, a
Claude Code settings file that points Claude Code at it, and its port. See
docs/guides/local-models.md.

Nothing here prints a model's name or an address of a model server: only the roles.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path

import yaml

import local_models

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = "factory/gateway/compose.yaml"
STATE = ".factory/gateway"          # git-ignored: config.yaml, key, claude-settings.json, port
SETTINGS = "claude-settings.json"
HOST = "127.0.0.1"
PUBLIC = {"coding": "local-coding", "fast": "local-fast"}
# A third name for the coding model, used only by the trial's helper agent. Nothing else
# uses it, and Claude Code's settings file never names it: so a call with this name proves
# that the helper's own name reached the gateway unchanged.
HELPER = "local-helper"
KEY_NAME = "LITELLM_MASTER_KEY"
INSIDE = "host.docker.internal"     # this machine, as the container sees it
WAIT_SECONDS = 120                  # for the gateway to answer after it was started
ANSWER_SECONDS = 180                # for one short question
QUESTION = "Answer with one word: ready"
GUIDE = "docs/guides/local-models.md"

# (method, url, headers, body) -> (status, text); None when nothing answered.
Fetch = Callable[..., tuple[int, str] | None]


class Commands:
    """How the gateway starts Docker. A test gives its own, so no test starts Docker."""

    def run(self, argv: list[str], cwd: Path, env: Mapping[str, str]) -> int:
        try:
            return subprocess.run(argv, cwd=cwd, env=dict(env), check=False).returncode
        except OSError:
            return 127


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


def real_fetch(method: str, url: str, headers: Mapping[str, str] | None = None,
               body: str | None = None) -> tuple[int, str] | None:
    """One request to the gateway on this machine. No proxy, no redirect. The body of an
    error is dropped: it can hold a model's name."""
    request = urllib.request.Request(url, method=method, headers=dict(headers or {}),
                                     data=None if body is None else body.encode("utf-8"))
    try:
        with OPENER.open(request, timeout=ANSWER_SECONDS if body else 5) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, ""
    except (OSError, http.client.HTTPException):
        return None


def container_address(address: str) -> str:
    """A server on this machine is not `localhost` inside the container."""
    parts = urllib.parse.urlsplit(address)
    if parts.hostname not in ("localhost", "127.0.0.1"):
        return address
    netloc = INSIDE + (f":{parts.port}" if parts.port else "")
    return urllib.parse.urlunsplit(parts._replace(netloc=netloc))


def config(local: local_models.Local, effort: Mapping[str, Mapping[str, str | None]]) -> dict:
    """The gateway's config. The keys are named by their variables, never written."""
    models = []
    for role in local_models.ROLES:
        params: dict[str, object] = {
            "model": f"{local.provider}/{local.model(role)}",
            "api_base": container_address(local.base(role)),
            "api_key": f"os.environ/{local_models.KEY_VARIABLE}",
            "use_chat_completions_api": True}      # Codex asks for /v1/responses
        if local.extra(role):
            params["extra_body"] = local.extra(role)
        models.append({"model_name": PUBLIC[role], "litellm_params": params,
                       "model_info": {"factory_effort": dict(effort.get(role) or {})}})
    models.append({**models[0], "model_name": HELPER})     # models[0]: the coding role
    return {"model_list": models,
            "litellm_settings": {"callbacks": "hooks.fixes", "drop_params": True},
            "general_settings": {"master_key": f"os.environ/{KEY_NAME}"}}


def claude_settings(port: int, key: str) -> dict:
    """The Claude Code settings file for the gateway: every model name is one of the roles."""
    return {"promptSuggestionEnabled": False,
            "env": {"ANTHROPIC_BASE_URL": f"http://{HOST}:{port}",
                    "ANTHROPIC_AUTH_TOKEN": key,
                    "ANTHROPIC_API_KEY": "",
                    "ANTHROPIC_MODEL": PUBLIC["coding"],
                    "ANTHROPIC_DEFAULT_OPUS_MODEL": PUBLIC["coding"],
                    "ANTHROPIC_DEFAULT_SONNET_MODEL": PUBLIC["coding"],
                    "ANTHROPIC_DEFAULT_HAIKU_MODEL": PUBLIC["fast"],
                    "CLAUDE_CODE_ENABLE_TELEMETRY": "0",
                    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                    "CLAUDE_CODE_ATTRIBUTION_HEADER": "0"}}


def _private(path: Path, text: str) -> None:
    """Write a file only its owner can read."""
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(text)


def _key(folder: Path) -> str:
    """The gateway's key: made once on this machine, then kept."""
    path = folder / "key"
    if path.is_file() and (found := path.read_text(encoding="utf-8").strip()):
        return found
    key = "sk-" + secrets.token_urlsafe(32)
    _private(path, key + "\n")
    return key


def _saved_ports(folder: Path) -> list[int]:
    """Every port a gateway was started on and not stopped, oldest first. One per line."""
    try:
        words = (folder / "port").read_text(encoding="utf-8").split()
        return [int(word) for word in words]
    except (OSError, ValueError):
        return []


def _saved_port(folder: Path) -> int | None:
    """The port of the gateway started last."""
    ports = _saved_ports(folder)
    return ports[-1] if ports else None


def _save_ports(folder: Path, ports: list[int]) -> None:
    path = folder / "port"
    if ports:
        path.write_text("".join(f"{port}\n" for port in ports), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def _is_up(answer: tuple[int, str] | None) -> bool:
    """A 200 whose body is a web page is some other server, not the gateway."""
    return answer is not None and answer[0] == 200 and not answer[1].lstrip().startswith("<")


def _port_here(root: Path, port: int | None) -> int:
    """The port named, else the one the gateway was started on, else the setting."""
    if port:
        return port
    if (saved := _saved_port(root / STATE)) is not None:
        return saved
    try:
        return local_models.load(root).gateway_port
    except local_models.LocalError:
        return 4000


def _compose(root: Path, port: int, *words: str) -> list[str]:
    return ["docker", "compose", "-p", f"factory-gateway-{port}", "-f", str(root / COMPOSE),
            *words]


def _err(text: str) -> None:
    print(text, file=sys.stderr)


def up(root: Path, port: int | None, commands: Commands, fetch: Fetch,
       environ: Mapping[str, str], sleep: Callable[[float], object]) -> int:
    try:
        local = local_models.load(root)
    except local_models.LocalError as error:
        _err(f"gateway: {error}")
        return 2
    port = port or local.gateway_port
    folder = root / STATE
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)     # config.yaml names the models and their addresses
    (folder / "config.yaml").write_text(
        yaml.safe_dump(config(local, local.effort), sort_keys=False), encoding="utf-8")
    key = _key(folder)
    settings = folder / SETTINGS
    _private(settings, json.dumps(claude_settings(port, key), indent=2) + "\n")
    _save_ports(folder, [*(p for p in _saved_ports(folder) if p != port), port])
    env = {**environ, KEY_NAME: key, "GATEWAY_PORT": str(port)}
    # A new container every time: the gateway reads its config only when it starts.
    up_words = ("up", "-d", "--force-recreate")
    code = commands.run(_compose(root, port, *up_words), root / Path(COMPOSE).parent, env)
    if code == 127:
        _err(f"gateway: Docker is not installed, or cannot start. See {GUIDE}.")
        return 2
    if code != 0:
        _err(f"gateway: docker compose stopped with exit {code}. See {GUIDE}.")
        return 2
    address = f"http://{HOST}:{port}"
    deadline = time.monotonic() + WAIT_SECONDS
    while not _is_up(fetch("GET", f"{address}/health/liveliness")):
        if time.monotonic() > deadline:
            _err(f"gateway: started, but no answer on {address} after {WAIT_SECONDS} s. Its "
                 f"log: docker compose -p factory-gateway-{port} logs litellm")
            return 2
        sleep(2)
    print(f"gateway: up on {address}, models {PUBLIC['coding']} and {PUBLIC['fast']}")
    print(f"Claude Code settings for it: {settings}")
    if local.gateway_claude_settings != str(settings):
        print(f"For the setup claude-code-local, put this line in {local_models.FILE}: "
              f"GATEWAY_CLAUDE_SETTINGS={settings}")
    print("Check it: make gateway-check. Stop it: make gateway-down.")
    return 0


def _compose_env(root: Path, port: int, environ: Mapping[str, str]) -> dict[str, str]:
    """Compose wants the key even to stop the gateway or read its log: it reads the file."""
    key_file = root / STATE / "key"
    key = key_file.read_text(encoding="utf-8").strip() if key_file.is_file() else "unused"
    return {**environ, KEY_NAME: key, "GATEWAY_PORT": str(port)}


def down(root: Path, port: int | None, commands: Commands, environ: Mapping[str, str]) -> int:
    """With a port: that gateway. Without: every one that was started and not stopped."""
    saved = _saved_ports(root / STATE)
    ports = [port] if port else saved or [_port_here(root, None)]
    failed = False
    for one in ports:
        code = commands.run(_compose(root, one, "down"), root / Path(COMPOSE).parent,
                            _compose_env(root, one, environ))
        if code != 0:
            _err(f"gateway: docker compose stopped with exit {code} (port {one}).")
            failed = True
            continue
        saved = [kept for kept in saved if kept != one]
        _save_ports(root / STATE, saved)
        print(f"gateway: stopped (port {one})")
    return 2 if failed else 0


def logs(root: Path, port: int | None, since: float,
         run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> str | None:
    """The gateway's log since a time (seconds since 1970), or None. Its `factory-call` lines
    (hooks.py) name models: whoever saves them writes roles instead."""
    port = _port_here(root, port)
    words = ("logs", "--no-color", "--since", str(int(since)), "--no-log-prefix", "litellm")
    try:
        done = run(_compose(root, port, *words), cwd=root / Path(COMPOSE).parent,
                   env=_compose_env(root, port, os.environ), capture_output=True, text=True,
                   check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _ask(fetch: Fetch, address: str, key: str, role: str) -> str | None:
    """None when the role's model answered; else one line that says what went wrong."""
    body = json.dumps({"model": PUBLIC[role], "max_tokens": 64,
                       "messages": [{"role": "user", "content": QUESTION}]})
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    answer = fetch("POST", f"{address}/v1/chat/completions", headers, body)
    if answer is None:
        return f"{role}: no answer from the gateway"
    status, text = answer
    if status != 200:
        return f"{role}: the gateway answered {status}"
    try:
        choices = json.loads(text).get("choices")
    except (ValueError, AttributeError):
        choices = None
    if not choices:
        return f"{role}: the answer was not a chat answer"
    return None


def check(root: Path, port: int | None, fetch: Fetch) -> int:
    port = _port_here(root, port)
    address = f"http://{HOST}:{port}"
    key_file = root / STATE / "key"
    answer = fetch("GET", f"{address}/health/liveliness")
    if not _is_up(answer) or not key_file.is_file():
        _err(f"gateway: no gateway answers on {address}. Start it: make gateway")
        return 2
    print(f"gateway: up on {address}")
    key = key_file.read_text(encoding="utf-8").strip()
    failed = False
    for role in local_models.ROLES:
        start = time.monotonic()
        problem = _ask(fetch, address, key, role)
        if problem:
            _err(problem)
            failed = True
        else:
            print(f"{role}: answered in {time.monotonic() - start:.1f} s")
    return 2 if failed else 0


def main(argv: list[str] | None = None, root: Path = ROOT, commands: Commands | None = None,
         fetch: Fetch = real_fetch, environ: Mapping[str, str] | None = None,
         sleep: Callable[[float], object] = time.sleep) -> int:
    parser = argparse.ArgumentParser(description="The factory's gateway for local models.")
    parser.add_argument("action", choices=("up", "down", "check"))
    parser.add_argument("--port", type=int, help="the port on 127.0.0.1 (default: GATEWAY_PORT)")
    args = parser.parse_args(argv)
    commands = commands or Commands()
    environ = os.environ if environ is None else environ
    if args.action == "up":
        return up(root, args.port, commands, fetch, environ, sleep)
    if args.action == "down":
        return down(root, args.port, commands, environ)
    return check(root, args.port, fetch)


if __name__ == "__main__":
    sys.exit(main())
