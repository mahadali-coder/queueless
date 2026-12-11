#!/usr/bin/env python3
"""triage: the error-reading agent of the watch. It decides nothing.

    python3 deploy/watch/triage.py < group.json      prints the model's answer as JSON, or null

The `read` job starts it as a child process, once per error group, with an environment of
exactly PATH, HOME, APP_MODEL_URL, APP_MODEL_NAME and APP_MODEL_KEY: no GitHub token, no
feedback token. Standard input holds one group (its key, error type, place, count and last
time), the list of the backend's module names and the last commits on `main` (sha7 and first
line). Nothing else: never request text, an error message, account data or IDs of people.

It makes one chat-completion call to the model of the `fast` role, with no tools and a
30-second limit, and asks for one JSON object {"key", "area", "suspect"}. It prints that object
if the answer is one JSON object of at most 2 KB, else `null`. It makes no call (prints `null`)
unless the address is `https://` or plain `http://` to 127.0.0.1, localhost or [::1]. It checks
nothing else: the caller keeps the answer only if `publish.check_guess` passes (the key is the
group's, `area` is a module or `unknown`, `suspect` is a given sha7 or null). It imports nothing
of the watch. Standard library only; runs on Python 3.12.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import IO, Any

LIMIT_SECONDS = 30
ANSWER_LIMIT = 2048
MAX_TOKENS = 200
ENV_NAMES = ("APP_MODEL_URL", "APP_MODEL_NAME", "APP_MODEL_KEY")

# Plain http only to this machine (the same rule as deploy/observe/apply.py and query.py).
THIS_HOST_URL = re.compile(r"http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?(/.*)?")
URL_PROBLEM = "APP_MODEL_URL is not https:// or http:// to 127.0.0.1, localhost or [::1]"

# One POST: (url, headers, body, timeout) -> the answer's text.
Post = Callable[[str, Mapping[str, str], bytes, float], str]


def url_problem(url: str) -> str | None:
    """Why the model address may not be used, or None. The key goes to it, so plain http:// is
    allowed only to 127.0.0.1, localhost or [::1]. The reason never holds the address."""
    if url.startswith("https://") or THIS_HOST_URL.fullmatch(url):
        return None
    return URL_PROBLEM


@dataclass(frozen=True)
class ModelConfig:
    """The `fast` role's address, name and key, from the job's secrets."""
    url: str
    name: str
    key: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> ModelConfig | None:
        """None when the address or the name is not set: the agent is not run."""
        url, name = env.get("APP_MODEL_URL", ""), env.get("APP_MODEL_NAME", "")
        if not url or not name:
            return None
        return cls(url=url, name=name, key=env.get("APP_MODEL_KEY", ""))


@dataclass(frozen=True)
class ErrorGroup:
    """What the agent may read of one error."""
    key: str
    kind: str
    place: str
    count: int
    last_at: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key is never sent on to another address."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPEN = urllib.request.build_opener(_NoRedirect).open


def _post(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> str:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    with _OPEN(request, timeout=timeout) as answer:
        return answer.read(200_000).decode("utf-8", "replace")


def prompt(group: ErrorGroup, modules: list[str], commits: list[tuple[str, str]]) -> list[
        dict[str, str]]:
    commit_lines = "\n".join(f"{sha} {line}" for sha, line in commits) or "(none)"
    system = (
        "You read one error group from a web app's production and guess where it comes from. "
        "Answer with one JSON object and nothing else: "
        '{"key": "<the key given>", "area": "<one module name, or unknown>", '
        '"suspect": "<one of the given sha7, or null>"}. '
        "Use only the values given. When unsure, answer unknown and null.")
    user = "\n".join([
        f"key: {group.key}", f"error type: {group.kind}", f"place: {group.place}",
        f"count: {group.count}", f"last seen (UTC): {group.last_at}",
        f"modules: {', '.join(modules)}", "last commits on main (sha7 and first line):",
        commit_lines])
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _content(raw: str) -> str | None:
    try:
        answer = json.loads(raw)
        content = answer["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    return content if isinstance(content, str) else None


def _one_object(content: str) -> dict[str, object] | None:
    text = content.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text[3:-3].removeprefix("json").strip()
    if len(text.encode()) > ANSWER_LIMIT:
        return None
    try:
        found = json.loads(text)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def ask(model: ModelConfig, group: ErrorGroup, modules: list[str],
        commits: list[tuple[str, str]], post: Post = _post) -> dict[str, object] | None:
    """One call; the answer as a JSON object of at most 2 KB, or None."""
    if url_problem(model.url):
        return None
    url = model.url.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if model.key:
        headers["Authorization"] = "Bearer " + model.key
    body = json.dumps({"model": model.name, "messages": prompt(group, modules, commits),
                       "max_tokens": MAX_TOKENS, "temperature": 0}).encode()
    try:
        raw = post(url, headers, body, LIMIT_SECONDS)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None
    content = _content(raw)
    return None if content is None else _one_object(content)


def main(stdin: IO[bytes] | None = None, environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    model = ModelConfig.from_env(env)
    answer: dict[str, object] | None = None
    try:
        payload = json.loads((stdin or sys.stdin.buffer).read(64_000))
        group = ErrorGroup(**payload["group"])
        modules = [str(m) for m in payload["modules"]]
        commits = [(str(sha), str(line)) for sha, line in payload["commits"]]
    except (ValueError, KeyError, TypeError):
        print("null")
        return 0
    if model is not None:
        answer = ask(model, group, modules, commits)
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
