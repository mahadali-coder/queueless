"""The next departure of each shuttle, read from the university's shuttle site.

The site gets nothing about a person: only a fixed address with a route number. An answer is kept
for 10 minutes (a failed read, 1 minute), and a site that cannot be read gives no time.
"""
import json
import re
import sqlite3
import threading
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import cast

from app.modules.queues.models import NextShuttle
from app.modules.queues.service import ISTANBUL

SITE = "https://shuttle.ozyegin.edu.tr/proxy-path.php?path=shuttle/"
TIMEOUT_SECONDS = 3
KEEP_SECONDS = 600
KEEP_FAILURE_SECONDS = 60
ROUTE = re.compile(r"route_id=(\d+)")
TIME = re.compile(r"\d{2}:\d{2}")

Fetch = Callable[[str], object]  # an address in, the JSON answer out


def fetch_json(url: str) -> object:
    """Ask the shuttle site (a POST with no body, as its own page does)."""
    request = urllib.request.Request(url, data=b"", method="POST")
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
        return json.loads(answer.read(1_000_000))


def _dict(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def parse_times(payload: object, weekend: bool) -> list[str]:
    """The `HH:MM` departures of the first period of the answer, for weekdays or the weekend."""
    periods = _list(_dict(payload).get("data"))
    for group in _list(_dict(periods[0]).get("data") if periods else None):
        fields = _dict(group)
        if str(fields.get("title_en", "")).upper().startswith("WEEKEND") == weekend:
            times = _list(fields.get("data"))
            return [t for t in times if isinstance(t, str) and TIME.fullmatch(t)]
    return []


def next_departure(times: list[str], now: datetime) -> tuple[str, int] | None:
    """The first time at or after `now` (Istanbul), and the whole minutes to it. A time before
    03:00 counts as after midnight when it is now 12:00 or later."""
    local = now.astimezone(ISTANBUL)
    current = local.hour * 60 + local.minute
    best: tuple[str, int] | None = None
    for text in times:
        hour, minute = int(text[:2]), int(text[3:])
        minutes = hour * 60 + minute + (1440 if local.hour >= 12 and hour < 3 else 0)
        if minutes >= current and (best is None or minutes < best[1]):
            best = (text, minutes)
    return None if best is None else (best[0], best[1] - current)


class ScheduleCache:
    def __init__(self, fetch: Fetch | None = None, clock: Callable[[], float] = time.monotonic):
        self.fetch = fetch
        self.clock = clock
        self.kept: dict[int, tuple[float, object | None]] = {}
        self.lock = threading.Lock()

    def payload(self, route_id: int) -> object | None:
        now = self.clock()
        with self.lock:
            kept = self.kept.get(route_id)
        if kept is not None:
            limit = KEEP_SECONDS if kept[1] is not None else KEEP_FAILURE_SECONDS
            if now - kept[0] < limit:
                return kept[1]
        try:
            answer: object | None = (self.fetch or fetch_json)(f"{SITE}{route_id}")
        except Exception:  # noqa: BLE001 - any failure to read the site means no time, never an error
            answer = None
        with self.lock:
            self.kept[route_id] = (now, answer)
        return answer

    def times(self, route_id: int, weekend: bool) -> list[str]:
        return parse_times(self.payload(route_id), weekend)


SCHEDULES = ScheduleCache()


def next_shuttles(
    conn: sqlite3.Connection, now: datetime, cache: ScheduleCache | None = None
) -> list[NextShuttle]:
    """One item for each shuttle place, the five routes read side by side."""
    schedules = cache or SCHEDULES
    places = [
        (int(row["id"]), str(row["info_url"] or ""))
        for row in conn.execute(
            "SELECT id, info_url FROM locations WHERE category = 'shuttle' ORDER BY id"
        )
    ]
    weekend = now.astimezone(ISTANBUL).weekday() >= 5

    def one(place: tuple[int, str]) -> NextShuttle:
        match = ROUTE.search(place[1])
        found = (
            next_departure(schedules.times(int(match.group(1)), weekend), now) if match else None
        )
        return NextShuttle(
            location_id=place[0],
            next=found[0] if found else None,
            minutes=found[1] if found else None,
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(one, places))
