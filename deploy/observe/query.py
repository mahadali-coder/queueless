#!/usr/bin/env python3
"""query: counts rows in OpenObserve, and nothing else. The owner runs it on the deploy host:

    python3 deploy/observe/query.py <search> [arg] --cred ~/.config/<service>-observe/reader.env

Prints `<stream>/<type> <count>` lines only, never a row. The searches are the named ones in
SEARCHES; `marker` takes one plain word (letters, digits, `-` and `_`) and counts the rows that
hold it, so a test request can prove that no request text reached OpenObserve (its count is 0).

It reads only the `--cred` file (OBSERVE_READER_USER, OBSERVE_READER_PASSWORD) and never
observe.env. Before any search it asks for the list of users, which only an admin may read:
when that answers 200, the credential can change OpenObserve, and query.py stops (exit 2)
without searching. Its calls are that one read, the stream lists and searches. OpenObserve
v1.1.0 has no read-only role, so every credential that can search is refused: count rows in
the web page instead (README.md, "Counting rows").

Standard library only; Python 3.12.
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, Protocol

ORG = "default"
KINDS = ("logs", "traces", "metrics")
HOUR = 3600
SEARCHES: dict[str, dict[str, Any]] = {
    "rows_last_hour": {"seconds": HOUR, "where": "", "arg": False},
    "marker": {"seconds": 24 * HOUR, "where": " WHERE match_all('{arg}')", "arg": True},
    "summary_7d": {"seconds": 7 * 24 * HOUR, "where": "", "arg": False},
}
PLAIN_ARG = re.compile(r"[A-Za-z0-9_-]{1,80}")
PLAIN_STREAM = re.compile(r"[A-Za-z0-9_.-]{1,120}")
PLAIN_URL = re.compile(r"https?://[A-Za-z0-9.\[\]:-]+(/[A-Za-z0-9._/-]*)?")
# Plain http sends the login in clear: only to this host.
THIS_HOST_URL = re.compile(r"http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?(/.*)?")
HTTP_TIMEOUT = 30


class Refused(Exception):
    """The credential can do more than read: no search is made."""


class SearchError(Exception):
    """OpenObserve did not answer a search."""


class Unreachable(Exception):
    """OpenObserve did not answer at all."""


class Client(Protocol):
    def call(self, method: str, path: str, body: object = None) -> tuple[int, Any]: ...


def check_reader(client: Client) -> None:
    status, _ = client.call("GET", f"/api/{ORG}/users")
    if status == 200:
        raise Refused("this credential can list users (an admin); use a read-only one")


def count(client: Client, name: str, arg: str | None) -> dict[str, int]:
    """Rows per stream (`<stream>/<type>`) for the named search."""
    search = SEARCHES[name]
    where = search["where"].format(arg=arg) if search["arg"] else ""
    end = int(time.time() * 1_000_000)
    start = end - search["seconds"] * 1_000_000
    counts: dict[str, int] = {}
    for kind in KINDS:
        status, listed = client.call("GET", f"/api/{ORG}/streams?type={kind}")
        if status != 200:
            raise SearchError(f"the {kind} streams could not be listed ({status})")
        names = sorted(str(s.get("name")) for s in (listed or {}).get("list", []))
        for stream in names:
            if not PLAIN_STREAM.fullmatch(stream):
                continue
            sql = f'SELECT count(*) AS c FROM "{stream}"{where}'
            status, answer = client.call(
                "POST", f"/api/{ORG}/_search?type={kind}",
                {"query": {"sql": sql, "start_time": start, "end_time": end, "from": 0,
                           "size": 1}})
            hits = (answer or {}).get("hits") if isinstance(answer, dict) else None
            if status != 200 or not isinstance(hits, list):
                raise SearchError(f"{stream}/{kind} could not be searched ({status})")
            value = hits[0].get("c", 0) if hits and isinstance(hits[0], dict) else 0
            counts[f"{stream}/{kind}"] = int(value)
    return counts


def read_cred(path: str) -> tuple[str, str]:
    values: dict[str, str] = {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            name, sep, value = line.strip().partition("=")
            if sep and not name.startswith("#"):
                values[name.strip()] = value.strip()
    return values.get("OBSERVE_READER_USER", ""), values.get("OBSERVE_READER_PASSWORD", "")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class HttpClient:
    def __init__(self, url: str, user: str, password: str) -> None:
        self.url = url.rstrip("/")
        self.token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.open = urllib.request.build_opener(_NoRedirect).open

    def call(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.url + path, data=data, method=method,
            headers={"Authorization": f"Basic {self.token}",
                     "Content-Type": "application/json"})
        try:
            with self.open(request, timeout=HTTP_TIMEOUT) as answer:
                status, raw = answer.status, answer.read(5_000_000)
        except urllib.error.HTTPError as error:
            status, raw = error.code, b""
        except (urllib.error.URLError, OSError) as error:  # refused, no route, timed out
            raise Unreachable from error
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None


def main(argv: list[str] | None = None, *,
         client: Callable[[str, str, str], Client] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Counts rows in OpenObserve.")
    parser.add_argument("search")
    parser.add_argument("arg", nargs="?")
    parser.add_argument("--cred", required=True, help="reader.env")
    parser.add_argument("--url", default="http://127.0.0.1:5080")
    args = parser.parse_args(argv)
    search = SEARCHES.get(args.search)
    if search is None:
        print(f"query: no search named {args.search!r}; the searches are "
              f"{', '.join(SEARCHES)}", file=sys.stderr)
        return 2
    if search["arg"] != (args.arg is not None) or (
            args.arg is not None and not PLAIN_ARG.fullmatch(args.arg)):
        print(f"query: {args.search} takes {'one plain word' if search['arg'] else 'nothing'}",
              file=sys.stderr)
        return 2
    if not PLAIN_URL.fullmatch(args.url):
        print("query: --url must be a plain http:// or https:// address with no login in it",
              file=sys.stderr)
        return 2
    if args.url.startswith("http://") and not THIS_HOST_URL.fullmatch(args.url):
        print("query: --url: plain http only to 127.0.0.1, localhost or [::1]; another host "
              "needs https://", file=sys.stderr)
        return 2
    user, password = read_cred(args.cred)
    oo = (client or HttpClient)(args.url, user, password)
    try:
        check_reader(oo)
        counts = count(oo, args.search, args.arg)
    except Refused as error:
        print(f"query: refused: {error}", file=sys.stderr)
        return 2
    except SearchError as error:
        print(f"query: {error}", file=sys.stderr)
        return 1
    except Unreachable:
        print(f"query: OpenObserve not reachable at {args.url}", file=sys.stderr)
        return 1
    for stream in sorted(counts):
        print(f"{stream} {counts[stream]}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
