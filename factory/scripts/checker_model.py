"""One call to the checker model of the spec review, through an OpenAI-style endpoint.

Built the way deploy/watch/triage.py builds its call: one POST to `<url>/chat/completions`,
no redirects (the key is never sent on to another address) and a time limit.

The settings: CHECKER_MODEL_URL, CHECKER_MODEL_NAME and CHECKER_MODEL_KEY from the environment
(CI's secrets); on a person's machine, what the environment does not set comes from
.factory/local.env (the address and the name) and from ~/.config/factory/checker-key (the key,
folder 700 and file 600). The key is optional: without one no Authorization header is sent.

The address rule (#365, rule B): https:// to any address. Plain http:// to this machine
(127.0.0.1, localhost, [::1]) and, with a warning, to a private address (10/8, 172.16/12,
192.168/16, fd00::/8). Any other http:// is refused. A host name is checked by what it resolves
to, at each call. No message here ever holds the key or the address.
"""
from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import socket
import stat
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import local_models

LIMIT_SECONDS = 300
MAX_TOKENS = 4000
ANSWER_LIMIT = 2_000_000
ENV_NAMES = ("CHECKER_MODEL_URL", "CHECKER_MODEL_NAME", "CHECKER_MODEL_KEY")
REQUIRED = ("CHECKER_MODEL_URL", "CHECKER_MODEL_NAME")      # the key is optional
LOCAL_NAMES = ("CHECKER_MODEL_URL", "CHECKER_MODEL_NAME")   # the ones .factory/local.env holds
# The settings machine_env reads from .factory/local.env (test_settings_named: each is named with a
# comment in the starter's files and in the settings table of docs/guides/the-gate.md). The key
# is no setting: the environment or ~/.config/factory/checker-key.
SETTINGS_READ = LOCAL_NAMES
URL_PROBLEM = ("CHECKER_MODEL_URL is not https://, or http:// to 127.0.0.1, localhost, [::1] "
               "or a private address (10/8, 172.16/12, 192.168/16, fd00::/8)")
UNRESOLVED = "CHECKER_MODEL_URL: its host name could not be resolved"
PRIVATE_WARNING = ("plain http:// to a private address: the key and the code cross the network "
                   "unencrypted")
LEAVES_WARNING = ("MODEL_PROFILE is local, but CHECKER_MODEL_URL is not on this machine or a "
                  "private address (or its host name does not resolve here): the spec review "
                  "and drift check send the code off your machines. ./factory-setup --ai sets "
                  "a checker you host")
KEY_FILE = "~/.config/factory/checker-key"
KEY_PROBLEM = "the checker key holds a space or a character that cannot be sent"
THIS_HOST_NAMES = ("localhost",)
PRIVATE = tuple(ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fd00::/8"))

Call = Callable[[str], str]
Resolve = Callable[[str], list[str]]


class ModelError(ValueError):
    """The model cannot be asked, or its answer is not a chat completion."""


def missing(env: Mapping[str, str]) -> list[str]:
    """The names of the settings that are needed and not set. Never their values."""
    return [name for name in REQUIRED if not env.get(name, "").strip()]


def _resolve(host: str) -> list[str]:
    """The addresses `host` resolves to now. OSError when it resolves to none."""
    return [str(info[4][0]) for info in socket.getaddrinfo(host, None)]


def _kind(address: str) -> str:
    """`this`, `private` or `public`: what one IP address is under the rule."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return "public"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "this"
    if any(ip.version == net.version and ip in net for net in PRIVATE):
        return "private"
    return "public"


def _judge(url: str, resolve: Resolve) -> tuple[str | None, str | None, str | None]:
    """(problem, warning, pinned): `pinned` is the checked IP to connect to when an http://
    host name was resolved here, so the connection goes where the check looked (no second
    lookup a DNS server could answer differently)."""
    if any(ch.isspace() or not ch.isprintable() for ch in url):
        return URL_PROBLEM, None, None
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018 - a port that is not a number raises here
    except ValueError:
        return URL_PROBLEM, None, None
    scheme = parts.scheme.lower()
    if scheme == "https" and host:
        return None, None, None
    if scheme != "http" or not host or parts.username is not None or parts.password is not None:
        return URL_PROBLEM, None, None
    if host.lower() in THIS_HOST_NAMES:
        return None, None, None
    pinned = None
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        addresses = [host]
    except ValueError:
        try:
            addresses = resolve(host)
        except (OSError, UnicodeError):
            return UNRESOLVED, None, None
        if not addresses:
            return UNRESOLVED, None, None
        pinned = addresses[0].split("%", 1)[0]
    kinds = {_kind(address) for address in addresses}
    if "public" in kinds:
        return URL_PROBLEM, None, None
    return None, PRIVATE_WARNING if "private" in kinds else None, pinned


def address_problem(url: str, resolve: Resolve = _resolve) -> tuple[str | None, str | None]:
    """(problem, warning) for the address under rule B. The problem names the rule; neither
    ever holds the address. A host name on http:// is judged by every address it resolves to.
    An address with a space or a control character in it is refused."""
    problem, warning, _ = _judge(url, resolve)
    return problem, warning


def leaves(url: str, resolve: Resolve = _resolve) -> bool:
    """True when a call to `url` may leave this machine and its private network: its host is
    not this machine or a private address (_kind, the address rule's own test), on https://
    too, or it cannot be resolved here. Never names the address."""
    try:
        host = urllib.parse.urlsplit(url.strip()).hostname
    except ValueError:
        return True
    if not host:
        return True
    if host.lower() in THIS_HOST_NAMES:
        return False
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        addresses = [host]
    except ValueError:
        try:
            addresses = resolve(host)
        except (OSError, UnicodeError):
            return True
    return not addresses or any(_kind(address) == "public" for address in addresses)


def _pinned_url(url: str, ip: str) -> str:
    """`url` with its host replaced by the IP the check looked at."""
    parts = urllib.parse.urlsplit(url)
    host = f"[{ip}]" if ":" in ip else ip
    netloc = host if parts.port is None else f"{host}:{parts.port}"
    return urllib.parse.urlunsplit(parts._replace(netloc=netloc))


def key_path(home: Path) -> Path:
    return home / ".config" / "factory" / "checker-key"


def read_key(home: Path) -> str | None:
    """The key from the key file, or None when there is none. ModelError when the file or its
    folder is a link, belongs to another user, or can be read by others: then the key is never
    read."""
    path = key_path(home)
    try:
        folder = os.lstat(path.parent)
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        raise ModelError(f"{KEY_FILE} cannot be read") from None
    if stat.S_ISLNK(folder.st_mode) or not stat.S_ISDIR(folder.st_mode):
        raise ModelError("~/.config/factory is a link or not a folder: delete it and set "
                         "the key again")
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ModelError(f"{KEY_FILE} is a link or not a plain file: delete it and set "
                         "the key again")
    if info.st_uid != os.getuid() or folder.st_uid != os.getuid():
        raise ModelError(f"{KEY_FILE} or its folder belongs to another user")
    if info.st_mode & 0o077 or folder.st_mode & 0o077:
        raise ModelError(f"{KEY_FILE} or its folder can be read by others: "
                         f"chmod 700 ~/.config/factory && chmod 600 {KEY_FILE}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding="utf-8") as handle:
        opened = os.fstat(fd)       # the file opened is the one checked: checked again
        if (not stat.S_ISREG(opened.st_mode) or opened.st_uid != os.getuid()
                or opened.st_mode & 0o077):
            raise ModelError(f"{KEY_FILE} changed while it was read: "
                             f"chmod 600 {KEY_FILE} and try again")
        key = handle.read().strip()
    return key or None


def _key_problem(key: str) -> str | None:
    if any(ch.isspace() or not ch.isprintable() or not ch.isascii() for ch in key):
        return KEY_PROBLEM
    return None


def write_key(home: Path, key: str) -> Path:
    """Write the key file: the folder 700, the file 600, never through a link, all at once."""
    if problem := _key_problem(key.strip()):
        raise ModelError(problem)
    path = key_path(home)
    path.parent.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.mkdir(path.parent, 0o700)
    folder = os.lstat(path.parent)
    if stat.S_ISLNK(folder.st_mode) or not stat.S_ISDIR(folder.st_mode):
        raise ModelError("~/.config/factory is a link or not a folder: delete it first")
    if folder.st_uid != os.getuid():
        raise ModelError("~/.config/factory belongs to another user: delete it first")
    os.chmod(path.parent, 0o700)
    new = path.with_name(".checker-key.new")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(new)
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, (key.strip() + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(new, path)
    return path


def _local(root: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """CHECKER_MODEL_URL and CHECKER_MODEL_NAME from .factory/local.env (or the file that
    FACTORY_LOCAL_ENV names), read by local_models.read_values. No .factory/local.env: nothing."""
    try:
        values = local_models.read_values(root, environ)
    except local_models.LocalError as error:
        raise ModelError(str(error)) from None
    return {name: values[name] for name in LOCAL_NAMES if values.get(name)}


def machine_url(root: Path, environ: Mapping[str, str]) -> str:
    """CHECKER_MODEL_URL as machine_env finds it (the environment, then .factory/local.env);
    empty when neither sets it or .factory/local.env cannot be read."""
    url = environ.get("CHECKER_MODEL_URL", "").strip()
    if url:
        return url
    try:
        return _local(root, environ).get("CHECKER_MODEL_URL", "")
    except ModelError:
        return ""


def machine_env(root: Path, environ: Mapping[str, str], home: Path) -> dict[str, str]:
    """The three CHECKER_MODEL_* values on a person's machine: the environment first, then
    .factory/local.env (the address and the name), then the key file. An empty key: no key."""
    env = {name: environ.get(name, "").strip() for name in ENV_NAMES}
    if not all(env[name] for name in LOCAL_NAMES):
        local = _local(root, environ)
        for name in LOCAL_NAMES:
            env[name] = env[name] or local.get(name, "")
    if not env["CHECKER_MODEL_KEY"]:
        env["CHECKER_MODEL_KEY"] = read_key(home) or ""
    return env


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _opener(url: str) -> urllib.request.OpenerDirector:
    """No redirects ever. Plain http:// also never goes through a proxy (http_proxy and the
    like): the key would cross to the proxy unencrypted. https:// keeps the proxy settings."""
    if urllib.parse.urlsplit(url).scheme.lower() == "http":
        return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    return urllib.request.build_opener(_NoRedirect)


def _post(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> str:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    with _opener(url).open(request, timeout=timeout) as answer:
        return answer.read(ANSWER_LIMIT).decode("utf-8", "replace")


def content(raw: str) -> str:
    try:
        text = json.loads(raw)["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ModelError("the answer is not a chat completion") from None
    if not isinstance(text, str):
        raise ModelError("the answer is not a chat completion")
    return text


def caller(env: Mapping[str, str], resolve: Resolve | None = None) -> Call:
    """A function that sends one text and returns the model's answer. ModelError when a
    setting is missing or the address may not be used: checked now and again at every call,
    as a host name may resolve to another address later. An empty key sends no Authorization
    header."""
    names = missing(env)
    if names:
        raise ModelError(f"not set: {', '.join(names)}")
    address = env["CHECKER_MODEL_URL"].strip()
    key = env.get("CHECKER_MODEL_KEY", "").strip()
    if problem := _key_problem(key):
        raise ModelError(problem)

    def check() -> str | None:
        problem, _, pinned = _judge(address, resolve or _resolve)
        if problem:
            raise ModelError(problem)
        return pinned
    check()
    url = address.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    model = env["CHECKER_MODEL_NAME"].strip()

    def call(text: str) -> str:
        pinned = check()        # resolved once per call; the connection goes to that IP
        sent = dict(headers)
        target = url
        if pinned:
            target = _pinned_url(url, pinned)
            sent["Host"] = urllib.parse.urlsplit(url).netloc
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": text}],
                           "max_tokens": MAX_TOKENS, "temperature": 0}).encode()
        try:
            raw = _post(target, sent, body, LIMIT_SECONDS)
        except urllib.error.HTTPError as error:
            if not key and error.code in (401, 403):
                raise ModelError(f"the server refused the call (HTTP {error.code}): "
                                 "no CHECKER_MODEL_KEY set") from None
            raise
        return content(raw)
    return call


def refusing(problem: ModelError) -> Call:
    """A Call that never sends: it raises `problem`."""
    def call(text: str) -> str:
        raise problem
    return call
