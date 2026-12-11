"""Clean a copy of the event log, store it by week, read it back. A person runs it.

  logs_archive.py archive         make logs-archive [PRUNE=yes] [FROM_CI=yes]
  logs_archive.py restore-test    make logs-restore-test
  logs_archive.py --ci-out <file> --root <folder>     the CI step after the gate

Cleaning keeps what is known; it does not hunt for what is bad. Each line keeps the common
fields and the listed `data` keys of its kind, each of its listed type. Everything else is
dropped and counted. Then the gate's secret scan reads the cleaned text, and a line it finds
something in is dropped and counted. A value that was dropped is never written or printed.
The archive is `<LOG_ARCHIVE_DIR>/<year>-W<week>/<source>.jsonl` with `<source>.sha256`.
Local lines older than LOG_KEEP_DAYS leave the local log only after the archive was read back.
Old lines that could not be archived leave with them: they are deleted, never copied, and
the report counts them by reason.
In CI, --ci-out cleans and scans the change folder's log into one file that CI keeps as the
artifact `factory-events`; FROM_CI=yes fetches those artifacts and cleans them once more.
See docs/guides/events.md.
"""
from __future__ import annotations

import argparse
import errno
import getpass
import hashlib
import json
import math
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import BinaryIO

import check
import events
import progress_check
import readiness

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
IDS = ("task_id", "run_id", "session_id", "actor")
REASON_MAX = 300
REASON_CHARS = re.compile(r"[A-Za-z0-9_.:/@\-\[\]+ ,()']*")
# Put in place of a reason that was dropped, when the line still has a null that needs one.
REMOVED = "The reason was removed when the log was archived."
TS = "%Y-%m-%dT%H:%M:%SZ"
NOT_JSON = "not valid JSON"
NOT_KNOWN = "not a known event"
SCAN_FOUND = "secret scan"
WEEK = re.compile(r"[0-9]{4}-W[0-9]{2}")
SOURCE = re.compile(r"local-[0-9a-f]{8}|ci-[0-9]{1,12}")
FINDING = re.compile(r"^Fingerprint:\s+events\.jsonl:[^\s:]+:([0-9]+)\s*$", re.MULTILINE)
LEAKS = re.compile(r"leaks found: ([0-9]+)")
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
_DROP = object()
CI_WORKFLOW = "factory-check"
CI_ARTIFACT = "factory-events"
CI_FILE = "factory-events.jsonl"
CI_DAYS = 90                    # how long GitHub keeps the artifact (the workflow says so)
CI_MAX_BYTES = 64 * 1024 * 1024
RUN_NUMBER = re.compile(r"[0-9]{1,12}")
# Old enough that nothing of a fetched artifact is ever taken out of its throwaway log.
NEVER = 100_000


class ArchiveError(Exception):
    """A step that could not be done. The message is one plain line and holds no value."""


@dataclass(frozen=True)
class Report:
    read: int             # lines of the local log that are JSON objects
    skipped: int          # lines that are not: half lines, bad bytes, other text
    dropped_fields: int   # fields cleaning took out of lines that were kept
    dropped_lines: int    # lines of an unknown kind, with a finding, or still not good
    written: int          # lines added to the archive
    already_there: int    # lines the archive had already
    trimmed: int          # old lines taken out of the local log
    deleted_unarchived: int  # old lines that could not be archived and were deleted
    reasons: Mapping[str, int] = field(default_factory=dict)   # those, counted by reason


# --- cleaning -----------------------------------------------------------------------------------

def _is_label(value: object) -> bool:
    return (isinstance(value, str) and len(value) <= events.LABEL_MAX
            and events.LABEL_CHARS.fullmatch(value) is not None)


def _is_number(value: object) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _leaf(kind: str, value: object) -> bool:
    if value is None:
        return True
    if kind == "number":
        return _is_number(value)
    if kind == "flag":
        return isinstance(value, bool)
    return _is_label(value)


def _counts(value: object) -> tuple[object, int]:
    """A mapping of counts with every part that breaks the rules taken out, and how many."""
    if not isinstance(value, Mapping):
        ok = value is None or isinstance(value, bool) or _is_number(value) or _is_label(value)
        return (value, 0) if ok else (_DROP, 1)
    kept: dict[str, object] = {}
    dropped = 0
    for key, item in value.items():
        cleaned, count = _counts(item) if _is_label(key) else (_DROP, 1)
        dropped += count
        if cleaned is not _DROP:
            kept[str(key)] = cleaned
    return kept, dropped


def _reason(value: object) -> bool:
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= REASON_MAX
            and REASON_CHARS.fullmatch(value) is not None)


def clean_counted(line: Mapping[str, object]) -> tuple[dict[str, object] | None, int]:
    """The line with only what the format knows, and the number of fields dropped.

    None for a kind the format does not know.
    """
    kind = line.get("event")
    keys = events.KINDS.get(kind) if isinstance(kind, str) else None
    if keys is None:
        return None, 0
    out: dict[str, object] = {}
    dropped = sum(1 for name in line if name not in (*events.COMMON, "reason"))
    nulled = False
    for name in events.COMMON:
        if name not in line:
            continue
        value = line[name]
        if name == "event":
            out[name] = kind
        elif name == "ts":
            if _is_label(value):
                out[name] = value
            else:
                dropped += 1
        elif name == "actor":
            if value is None or value in events.ACTORS:
                out[name] = value
            else:
                out[name], nulled, dropped = None, True, dropped + 1
        elif name in IDS:
            if value is None or _is_label(value):
                out[name] = value
            else:
                out[name], nulled, dropped = None, True, dropped + 1
        else:
            out[name], count = _data(keys, value)
            dropped += count
    reason = line.get("reason")
    if "reason" in line and _reason(reason):
        out["reason"] = reason
    else:
        if "reason" in line:
            dropped += 1
        data = out.get("data")
        has_null = any(out.get(name, "") is None for name in IDS) or (
            isinstance(data, Mapping) and None in data.values())
        if has_null and (nulled or "reason" in line):
            out["reason"] = REMOVED
    return out, dropped


def _data(keys: Mapping[str, events.Kind], value: object) -> tuple[dict[str, object], int]:
    if not isinstance(value, Mapping):
        return {}, 1
    kept: dict[str, object] = {}
    dropped = 0
    for key, item in value.items():
        kind = keys.get(key) if isinstance(key, str) else None
        if kind == "counts":
            cleaned, count = _counts(item) if isinstance(item, Mapping) or item is None else (
                _DROP, 1)
        elif kind is not None and _leaf(kind, item):
            cleaned, count = item, 0
        else:
            cleaned, count = _DROP, 1
        dropped += count
        if cleaned is not _DROP:
            kept[str(key)] = cleaned
    return kept, dropped


def clean(line: Mapping[str, object]) -> dict[str, object] | None:
    """Decision 8 of the plan, without the scan. None for a kind the format does not know."""
    return clean_counted(line)[0]


def _cleaned_text(item: Mapping[str, object]) -> tuple[str | None, int]:
    """The cleaned line as one JSON text and the fields dropped; None for a line that is not
    kept: an unknown kind, one that still breaks the format, or one without a time."""
    cleaned, count = clean_counted(item)
    if cleaned is None or events.problems(cleaned) or not _week_or_none(cleaned):
        return None, 0
    return json.dumps(cleaned), count


# --- the secret scan ----------------------------------------------------------------------------

def scan(lines: Sequence[str], scanner: str) -> set[int]:
    """The places (from 0) in `lines` of the lines the gate's secret scan finds something in.

    Raises ArchiveError when the scanner did not run or its answer cannot be read.
    """
    if not lines:
        return set()
    code, output = check.scan_texts(scanner, {"events.jsonl": "\n".join(lines) + "\n"})
    output = COLOUR.sub("", output)
    findings = [int(number) - 1 for number in FINDING.findall(output)]
    found = set(findings)
    if code == 0 and not found:
        return set()
    leaks = LEAKS.search(output)
    # every finding must name its line, or a line with a secret could slip through
    if not found or leaks is None or int(leaks.group(1)) != len(findings) or not all(
            0 <= place < len(lines) for place in found):
        raise ArchiveError(f"the secret scan did not run (exit code {code}). Nothing was "
                           "written. Check SECRET_SCAN_CMD and that the scanner is installed.")
    return found


# --- the archive --------------------------------------------------------------------------------

def week(ts: str) -> str:
    """The ISO week in UTC of a time of the log: `2026-W42`."""
    year, number, _ = datetime.strptime(ts, TS).replace(tzinfo=UTC).isocalendar()
    return f"{year}-W{number:02d}"


def source_name(environ: Mapping[str, str]) -> str:
    """`ci-<run number>` in CI, else `local-` and eight hex characters of a hash of the user
    and host name. The names themselves are never written."""
    number = environ.get("GITHUB_RUN_NUMBER", "")
    if environ.get("CI", "").strip().lower() in ("1", "true") and re.fullmatch(
            r"[0-9]{1,12}", number):
        return f"ci-{number}"
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = str(os.getuid())
    digest = hashlib.sha256(f"{user}@{socket.gethostname()}".encode()).hexdigest()
    return f"local-{digest[:8]}"


def _pieces(raw: bytes) -> list[bytes]:
    """The lines of the log, each with its line end, so that joined they give `raw` again."""
    parts = raw.split(b"\n")
    return [part + b"\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def _parse(piece: bytes) -> dict[str, object] | None | bool:
    """A JSON object; False for a blank line; None for a line that is not a JSON object.

    The same rules as events.read_events, one line at a time.
    """
    if not piece.strip():
        return False
    try:
        item = json.loads(piece.decode("utf-8"))
    except ValueError:
        return None
    return item if isinstance(item, dict) else None


def _read_back(path: Path) -> bytes:
    return path.read_bytes()


def _write_whole(path: Path, data: bytes) -> None:
    """Write a new file, never through a link, and make sure it is on the disk."""
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_new(path: Path, data: bytes) -> None:
    """Write `<path>.new`, then rename it to `path`. No `.new` is left behind on a failure."""
    new = path.with_name(path.name + ".new")
    try:
        _write_whole(new, data)
        os.replace(new, path)
    except BaseException:
        new.unlink(missing_ok=True)
        raise


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def archive(root: Path, folder: Path, source: str, now: datetime, keep_days: int,
            scanner: str) -> Report:
    """Clean the local log, add it to the archive by week, read every week back, then trim.

    Raises ArchiveError or OSError when a step fails; the local log is then as it was.
    """
    if not SOURCE.fullmatch(source):
        raise ArchiveError("the source name is not one this archive makes.")
    log = root / ".factory" / "log" / "events.jsonl"
    if log.is_symlink():
        raise ArchiveError("the local log is a link. Nothing was written.")
    try:
        raw = log.read_bytes()
    except FileNotFoundError:
        raw = b""
    pieces = _pieces(raw)
    read = skipped = dropped_fields = dropped_lines = 0
    texts: list[str] = []
    origin: list[int] = []     # for each text, the place of its piece
    why: dict[int, str] = {}      # for each line that is not archived, the reason
    times: dict[int, datetime | None] = {}    # each line that is not blank, and its time
    for place, piece in enumerate(pieces):
        item = _parse(piece)
        if item is False:
            continue
        times[place] = _time_of(item)
        if not isinstance(item, dict):
            skipped += 1
            why[place] = NOT_JSON
            continue
        read += 1
        text, count = _cleaned_text(item)
        if text is None:
            dropped_lines += 1
            why[place] = NOT_KNOWN
            continue
        dropped_fields += count
        texts.append(text)
        origin.append(place)
    found = scan(texts, scanner)
    dropped_lines += len(found)
    for number in found:
        why[origin[number]] = SCAN_FOUND
    by_week: dict[str, list[str]] = {}
    archived: dict[int, datetime] = {}     # the place of each archived piece, and its time
    for number, text in enumerate(texts):
        if number in found:
            continue
        ts = str(json.loads(text)["ts"])
        by_week.setdefault(week(ts), []).append(text)
        archived[origin[number]] = _when(ts)
    for name in sorted(by_week):     # every week first, so that a bad one stops all writing
        _verify_week(folder / name, source)
    written = already = 0
    for name in sorted(by_week):
        added, there = _add_week(folder / name, source, by_week[name])
        written, already = written + added, already + there
    for name in sorted(by_week):
        _check_week(folder / name, source, by_week[name])
    cutoff = now - timedelta(days=keep_days)
    old = {place for place, when in archived.items() if when < cutoff}
    gone = _old_unarchived(times, set(archived), cutoff)
    if old or gone:
        _trim(log, raw, [piece for place, piece in enumerate(pieces)
                         if place not in old and place not in gone])
    reasons = Counter(why.get(place, NOT_KNOWN) for place in gone)
    return Report(read, skipped, dropped_fields, dropped_lines, written, already, len(old),
                  len(gone), dict(reasons))


def _time_of(item: object) -> datetime | None:
    ts = item.get("ts") if isinstance(item, dict) else None
    try:
        return _when(ts) if isinstance(ts, str) else None
    except ValueError:
        return None


def _old_unarchived(times: Mapping[int, datetime | None], archived: set[int],
                    cutoff: datetime) -> set[int]:
    """The places of old lines that did not go to the archive. A line without a time that can be
    read counts as old only when the nearest dated line before it and the nearest after it are
    both old.
    These are deleted with the archived old lines, in the same step, after the read-back."""
    def old(when: datetime | None) -> bool:
        return when is not None and when < cutoff
    dated = [(place, when) for place, when in times.items() if when is not None]
    gone = set()
    for place, when in times.items():
        if place in archived:
            continue
        if when is not None:
            if old(when):
                gone.add(place)
        else:
            before = [w for p, w in dated if p < place]
            after = [w for p, w in dated if p > place]
            if before and after and old(before[-1]) and old(after[0]):
                gone.add(place)
    return gone


def _verify_week(place: Path, source: str) -> None:
    """A week the archive has already must still match its hash before a line is added."""
    target = place / f"{source}.jsonl"
    sums = place / f"{source}.sha256"
    if not target.exists():
        if sums.exists():
            raise ArchiveError(f"week {place.name} of {source} has a hash file but no "
                               f"{target.name}; run make logs-restore-test.")
        return
    stored = sums.read_text(encoding="utf-8").split() if sums.is_file() else []
    if not target.is_file() or not stored or stored[0] != _sha(target.read_bytes()):
        raise ArchiveError(f"week {place.name} of {source} does not match its hash; "
                           "run make logs-restore-test.")


def _week_or_none(line: Mapping[str, object]) -> str | None:
    try:
        return week(str(line["ts"]))
    except (KeyError, ValueError):
        return None


def _when(ts: str) -> datetime:
    return datetime.strptime(ts, TS).replace(tzinfo=UTC)


def _lines(data: bytes) -> list[str]:
    return [text for text in data.decode("utf-8", errors="replace").split("\n") if text]


def _add_week(place: Path, source: str, texts: list[str]) -> tuple[int, int]:
    """Add the lines this week of the archive does not have yet. Same lines count as many times
    as they come, so a line written twice in the log is kept twice, and only once more never."""
    place.mkdir(exist_ok=True)
    target = place / f"{source}.jsonl"
    before = target.read_bytes() if target.is_file() else None
    old = before or b""
    if old and not old.endswith(b"\n"):
        old += b"\n"
    have = Counter(_lines(old))
    new: list[str] = []
    for text in texts:
        if have[text]:
            have[text] -= 1
        else:
            new.append(text)
    data = old + "".join(text + "\n" for text in new).encode("utf-8")
    if data != before:
        _write_new(target, data)
    _write_new(place / f"{source}.sha256", f"{_sha(data)}  {target.name}\n".encode())
    return len(new), len(texts) - len(new)


def _check_week(place: Path, source: str, texts: list[str]) -> None:
    """Read the week back: its hash is the one stored, and it holds every line of this run."""
    data = _read_back(place / f"{source}.jsonl")
    stored = (place / f"{source}.sha256").read_text(encoding="utf-8").split()
    have = Counter(_lines(data))
    if not stored or stored[0] != _sha(data) or Counter(texts) - have:
        raise ArchiveError(f"the archive week {place.name} did not read back as it was "
                           "written. The local log was not trimmed.")


TRIM_WAIT = 30.0     # seconds the trim waits for the writers, which hold the lock for a moment


def _trim(log: Path, raw: bytes, kept: list[bytes]) -> None:
    """Rewrite the local log without the old lines. Lines added since it was read stay.

    The exclusive lock of the log is held for the read, the rewrite and the rename only, so
    a hook that writes at that moment waits and then adds its line to the new log. A line
    that came in without the lock (a writer that waited too long) is still kept: the old file
    stays open here, so what came after `current` is copied into the new log after the rename."""
    with events.log_lock(log.parents[2], True, TRIM_WAIT) as taken:
        if not taken:
            raise ArchiveError("the lock of the local log could not be taken. It was not "
                               "trimmed; run it again.")
        _trim_locked(log, raw, kept)


def _trim_locked(log: Path, raw: bytes, kept: list[bytes]) -> None:
    for _ in range(3):
        with log.open("rb") as old:
            current = old.read()
            if not current.startswith(raw):
                raise ArchiveError("the local log changed while it was archived. It was not "
                                   "trimmed; run it again.")
            new = log.with_name(log.name + ".new")
            try:
                _write_whole(new, b"".join(kept) + current[len(raw):])
                if log.stat().st_size == len(current):
                    os.replace(new, log)
                    _add_late(log, old)
                    return
            finally:
                new.unlink(missing_ok=True)   # also when a line came in meanwhile: start again
    raise ArchiveError("the local log kept growing while it was trimmed. It was not trimmed; "
                       "run it again.")


def _add_late(log: Path, old: BinaryIO) -> None:
    """Copy the lines a hook wrote to the old file around the rename into the new log."""
    late = old.read()
    if late:
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        try:
            os.write(fd, late)
        finally:
            os.close(fd)


# --- the restore test and old weeks -------------------------------------------------------------

def restore_test(folder: Path) -> list[str]:
    """One sentence per problem of the archive. Empty when every week reads back well."""
    found: list[str] = []
    weeks = sorted(p for p in folder.iterdir() if p.is_dir() and WEEK.fullmatch(p.name))
    if not weeks:
        return ["The archive holds no week."]
    for place in weeks:
        for target in sorted(place.glob("*.jsonl")):
            found.extend(_restore_one(place, target))
        for sums in sorted(place.glob("*.sha256")):
            if not sums.with_suffix(".jsonl").is_file():
                found.append(f"{place.name}/{sums.name}: there is no {sums.stem}.jsonl for it.")
    return found


def _restore_one(place: Path, target: Path) -> list[str]:
    name = f"{place.name}/{target.name}"
    sums = target.with_suffix(".sha256")
    data = target.read_bytes()
    if not sums.is_file():
        return [f"{name}: its hash file {sums.name} is missing."]
    stored = sums.read_text(encoding="utf-8").split()
    if not stored or stored[0] != _sha(data):
        return [f"{name}: the file is not the one its hash file {sums.name} names."]
    found: list[str] = []
    for number, piece in enumerate(_pieces(data), start=1):
        item = _parse(piece)
        if not isinstance(item, dict):
            found.append(f"{name}: line {number} is not a JSON object.")
        elif events.problems(item):
            found.append(f"{name}: line {number} does not follow the event format.")
    return found


def _months_back(day: date, months: int) -> date:
    total = day.year * 12 + day.month - 1 - months
    year, month = divmod(total, 12)
    for last in (day.day, 30, 29, 28):
        try:
            return date(year, month + 1, last)
        except ValueError:
            continue
    return date(year, month + 1, 28)


def old_weeks(folder: Path, now: datetime, keep_months: int) -> list[Path]:
    """The archive weeks whose last day is more than `keep_months` months before now."""
    cutoff = _months_back(now.date(), keep_months)
    found: list[Path] = []
    for place in sorted(folder.iterdir()):
        if place.is_symlink() or not place.is_dir() or not WEEK.fullmatch(place.name):
            continue
        year, number = int(place.name[:4]), int(place.name[6:])
        try:
            sunday = date.fromisocalendar(year, number, 7)
        except ValueError:
            continue
        if sunday < cutoff:
            found.append(place)
    return found


# --- CI: the gate's events as an artifact, and fetching them back -------------------------------

class LinkError(Exception):
    """The log, or a folder on the way to it, is a symbolic link."""


def _too_large() -> ArchiveError:
    return ArchiveError(f"the event log is larger than {CI_MAX_BYTES // 2**20} MB.")


def _read_no_link(root: Path, parts: Sequence[str]) -> bytes | None:
    """The bytes of `root/<parts>`, opened one folder at a time without following a link.

    None when the file is not there. Raises LinkError for a link on the way, ArchiveError for
    a file that is not a plain file or is too large.
    """
    # O_NONBLOCK: a pipe planted in place of the file must not hold the step.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    try:
        for number, part in enumerate(parts):
            last = number == len(parts) - 1
            try:
                new = os.open(part, flags | (0 if last else os.O_DIRECTORY), dir_fd=fd)
            except FileNotFoundError:
                return None
            except OSError as error:
                if error.errno in (errno.ELOOP, errno.ENOTDIR, errno.EMLINK):
                    raise LinkError from None
                raise
            os.close(fd)
            fd = new
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError("the event log is not a plain file.")
        if info.st_size > CI_MAX_BYTES:
            raise _too_large()
        chunks: list[bytes] = []
        size = 0
        while chunk := os.read(fd, 1 << 20):
            chunks.append(chunk)
            size += len(chunk)
            if size > CI_MAX_BYTES:
                raise _too_large()
        return b"".join(chunks)
    finally:
        os.close(fd)


def ci_out(root: Path, out: Path, scanner: str) -> str:
    """Clean and scan the log of `root` into `out`, for CI to keep. One line that says what
    was done. Any old `out` is removed first, so only what this run cleaned is uploaded.

    Raises LinkError or ArchiveError; `out` is then not there.
    """
    out.unlink(missing_ok=True)
    raw = _read_no_link(root, (".factory", "log", "events.jsonl"))
    if raw is None:
        return "no event log in this folder; nothing kept."
    texts: list[str] = []
    read = skipped = dropped_fields = dropped_lines = 0
    for piece in _pieces(raw):
        item = _parse(piece)
        if item is False:
            continue
        if not isinstance(item, dict):
            skipped += 1
            continue
        read += 1
        text, count = _cleaned_text(item)
        if text is None:
            dropped_lines += 1
            continue
        dropped_fields += count
        texts.append(text)
    found = scan(texts, scanner)
    kept = [text for number, text in enumerate(texts) if number not in found]
    dropped_lines += len(found)
    counts = (f"read {read} lines, skipped {skipped} that are not JSON, dropped "
              f"{dropped_fields} fields and {dropped_lines} lines")
    if not kept:
        return f"{counts}; no line to keep."
    _write_new(out, "".join(text + "\n" for text in kept).encode("utf-8"))
    return f"{counts}; kept {len(kept)} lines for the artifact {CI_ARTIFACT}."


def _ci_out_command(root: Path, out: Path) -> int:
    """The CI step. It never fails the job: every way it can end is exit 0 and one line."""
    written = False
    try:
        scanner = progress_check.read_setting(DEFAULT_ROOT, "SECRET_SCAN_CMD", "gitleaks")
        message = ci_out(root, out, scanner)
        written = message.endswith(f"the artifact {CI_ARTIFACT}.")
    except LinkError:
        message = ("the event log or a folder on the way to it is a link, or not a plain "
                   "file or folder; nothing kept.")
    except ArchiveError as error:
        message = f"{error} Nothing kept."
    except Exception:   # noqa: BLE001 - the job goes on, and no message may hold a value
        message = "the events could not be cleaned; nothing kept."
    if not written:
        try:
            out.unlink(missing_ok=True)
        except OSError:
            pass
    print(f"logs-ci: {message}")
    return 0


@dataclass(frozen=True)
class Fetched:
    fetched: list[str]      # the sources added: ci-<run number>
    there: int              # runs the archive had already
    no_events: int          # runs without an artifact that could be downloaded
    dropped_fields: int
    dropped_lines: int


def _runs(gh: readiness.Tools, now: datetime) -> list[tuple[str, str]] | str:
    """(run number, run ID) of the gate's runs of the last CI_DAYS days, or why not."""
    since = (now - timedelta(days=CI_DAYS)).strftime("%Y-%m-%d")
    answer = gh.gh(["run", "list", "--workflow", CI_WORKFLOW, "--created", f">={since}",
                    "--limit", "1000", "--json", "number,databaseId,createdAt"])
    if answer is None:
        return "gh is not installed"
    code, text = answer
    if code != 0:
        return f"gh gave no answer (exit {code})"
    try:
        runs = json.loads(text)
    except ValueError:
        return "gh did not answer with JSON"
    if not isinstance(runs, list):
        return "gh did not answer with a list"
    found: list[tuple[str, str]] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        number, ident = run.get("number"), run.get("databaseId")
        if (isinstance(number, int) and isinstance(ident, int) and not isinstance(number, bool)
                and RUN_NUMBER.fullmatch(str(number)) and RUN_NUMBER.fullmatch(str(ident))):
            found.append((str(number), str(ident)))
    return found


def _in_archive(folder: Path, source: str) -> bool:
    return any((place / f"{source}.jsonl").exists() for place in folder.iterdir()
               if place.is_dir() and WEEK.fullmatch(place.name))


def from_ci(folder: Path, now: datetime, scanner: str, gh: readiness.Tools) -> Fetched | str:
    """Download the artifact of each run the archive does not have yet, and add it as
    `<week>/ci-<run number>.jsonl`. An artifact is never trusted: its lines are cleaned and
    scanned again, the same way as the local log. A str says why nothing was asked.

    Raises ArchiveError or OSError when the archive cannot be written.
    """
    runs = _runs(gh, now)
    if isinstance(runs, str):
        return runs
    fetched: list[str] = []
    there = no_events = fields = lines = 0
    for number, ident in sorted(set(runs), key=lambda run: int(run[0])):
        source = f"ci-{number}"
        if _in_archive(folder, source):
            there += 1
            continue
        with tempfile.TemporaryDirectory() as tmp:
            download = Path(tmp) / "download"
            answer = gh.gh(["run", "download", ident, "--name", CI_ARTIFACT, "--dir",
                            str(download)])
            raw = None
            if answer is not None and answer[0] == 0:
                try:
                    raw = _read_no_link(download, (CI_FILE,))
                except (LinkError, ArchiveError):
                    raw = None
            if not raw:
                no_events += 1
                continue
            copy = Path(tmp) / "copy"
            log = copy / ".factory" / "log" / "events.jsonl"
            log.parent.mkdir(parents=True)
            log.write_bytes(raw)
            report = archive(copy, folder, source, now, NEVER, scanner)
        fields += report.dropped_fields
        lines += report.dropped_lines
        if report.written or report.already_there:
            fetched.append(source)
        else:
            no_events += 1
    return Fetched(fetched, there, no_events, fields, lines)


def _from_ci_command(root: Path, folder: Path, now: datetime, keep_months: int,
                     tools: readiness.Tools | None) -> int:
    command = "logs-archive"
    tools = tools or readiness.Tools(gh=readiness.real_gh(root), run_tests=lambda repo: None)
    scanner = progress_check.read_setting(root, "SECRET_SCAN_CMD", "gitleaks")
    try:
        done = from_ci(folder, now, scanner, tools)
    except ArchiveError as error:
        return _say(command, str(error))
    except OSError as error:
        return _say(command, f"a file could not be written or read ({error.strerror}).")
    if isinstance(done, str):
        print(f"{command}: {done}; nothing fetched from CI.")
        return 0
    names = ", ".join(done.fetched) or "none"
    print(f"{command}: fetched the events of {len(done.fetched)} CI runs ({names}); "
          f"{done.there} were in the archive already; {done.no_events} had no events.")
    print(f"{command}: dropped {done.dropped_fields} fields and {done.dropped_lines} lines in "
          "cleaning and the secret scan. Every week read back as written.")
    return _old_weeks_command(command, folder, now, keep_months)


# --- the command --------------------------------------------------------------------------------

def folder_problem(root: Path, folder: Path) -> str | None:
    """Why this archive folder may not be used, in one sentence. None when it may."""
    if not folder.is_dir():
        return "The folder in LOG_ARCHIVE_DIR does not exist. Make it first."
    if not os.access(folder, os.W_OK | os.X_OK):
        return "The folder in LOG_ARCHIVE_DIR cannot be written."
    if folder.resolve().is_relative_to(root.resolve()):
        try:
            done = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--",
                                   str(folder.resolve())], capture_output=True, check=False,
                                  stdin=subprocess.DEVNULL, timeout=30)
            ignored = done.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ignored = False
        if not ignored:
            return ("The folder in LOG_ARCHIVE_DIR is inside the repository and git does not "
                    "ignore it. Choose a folder outside it, or one git ignores.")
    return None


def settings(root: Path) -> tuple[str, int, int]:
    """LOG_ARCHIVE_DIR, LOG_KEEP_DAYS and ARCHIVE_KEEP_MONTHS. The environment wins."""
    values = []
    for name, default in (("LOG_KEEP_DAYS", "30"), ("ARCHIVE_KEEP_MONTHS", "12")):
        text = progress_check.read_setting(root, name, default)
        if not re.fullmatch(r"[0-9]{1,4}", text) or int(text) < 1:
            raise ArchiveError(f"{name} must be a whole number above 0.")
        values.append(int(text))
    return progress_check.read_setting(root, "LOG_ARCHIVE_DIR", ""), values[0], values[1]


def _say(command: str, message: str) -> int:
    print(f"{command}: {message}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None, root: Path | None = None,
         now: datetime | None = None, tools: readiness.Tools | None = None) -> int:
    parser = argparse.ArgumentParser(prog="logs_archive.py",
                                     description="Archive the event log, or read it back.")
    parser.add_argument("command", nargs="?", choices=("archive", "restore-test"))
    parser.add_argument("--ci-out", help="CI: clean the log of --root into this file")
    parser.add_argument("--root", help="CI: the folder of the change")
    args = parser.parse_args(argv)
    if args.ci_out is not None:
        if args.command is not None or args.root is None:
            parser.error("--ci-out needs --root and no command")
        return _ci_out_command(Path(args.root), Path(args.ci_out))
    if args.command is None or args.root is not None:
        parser.error("give a command: archive or restore-test")
    root = root or DEFAULT_ROOT
    now = now or datetime.now(UTC)
    command = "logs-" + args.command
    try:
        name, keep_days, keep_months = settings(root)
    except ArchiveError as error:
        return _say(command, str(error))
    if not name:
        return _say(command, "LOG_ARCHIVE_DIR is not set. Set it in the environment or in "
                    ".factory/config.env (see docs/guides/events.md).")
    folder = Path(name) if Path(name).is_absolute() else root / name
    if args.command == "restore-test":
        return _restore_command(folder)
    problem = folder_problem(root, folder)
    if problem:
        return _say(command, problem)
    if os.environ.get("FROM_CI") == "yes":
        return _from_ci_command(root, folder, now, keep_months, tools)
    scanner = progress_check.read_setting(root, "SECRET_SCAN_CMD", "gitleaks")
    source = source_name(os.environ)
    try:
        report = archive(root, folder, source, now, keep_days, scanner)
    except ArchiveError as error:
        return _say(command, str(error))
    except OSError as error:
        return _say(command, f"a file could not be written or read ({error.strerror}). "
                    "The local log was not trimmed.")
    print(f"{command}: read {report.read} lines; skipped {report.skipped} that are not JSON.")
    print(f"{command}: dropped {report.dropped_fields} fields and {report.dropped_lines} lines "
          "in cleaning and the secret scan.")
    print(f"{command}: wrote {report.written} new lines as {source}; {report.already_there} "
          "were there already. Every week read back as written.")
    print(f"{command}: removed {report.trimmed} local lines older than {keep_days} days.")
    if report.deleted_unarchived:
        why = ", ".join(f"{name}: {count}" for name, count in sorted(report.reasons.items()))
        print(f"{command}: {report.deleted_unarchived} lines older than {keep_days} days could "
              f"not be archived and were deleted ({why}).")
    old_files = remove_old_session_files(root, now, keep_days)
    print(f"{command}: removed {old_files} session files (run-*, prompts-*) older than "
          f"{keep_days} days.")
    return _old_weeks_command(command, folder, now, keep_months)


def remove_old_session_files(root: Path, now: datetime, keep_days: int) -> int:
    """Remove the `run-*` and `prompts-*` files of .factory/log that were last changed more
    than `keep_days` days ago. Their sessions are over. Returns how many went."""
    folder = root / ".factory" / "log"
    try:
        if folder.is_symlink() or not folder.resolve().is_relative_to(root.resolve()):
            return 0        # never reach out through a link the change could have added
    except OSError:
        return 0
    cutoff = (now - timedelta(days=keep_days)).timestamp()
    gone = 0
    for pattern in ("run-*", "prompts-*"):
        for path in sorted(folder.glob(pattern)):
            try:
                if path.is_file() and not path.is_symlink() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    gone += 1
            except OSError:
                continue       # a file that stays is not an error
    return gone


def _old_weeks_command(command: str, folder: Path, now: datetime, keep_months: int) -> int:
    old = old_weeks(folder, now, keep_months)
    if not old:
        print(f"{command}: no archive week is older than {keep_months} months.")
        return 0
    names = ", ".join(place.name for place in old)
    if os.environ.get("PRUNE") != "yes":
        print(f"{command}: {len(old)} archive weeks are older than {keep_months} months: "
              f"{names}. PRUNE=yes deletes them.")
        return 0
    for place in old:
        shutil.rmtree(place)
    print(f"{command}: deleted {len(old)} archive weeks older than {keep_months} months: "
          f"{names}.")
    return 0


def _restore_command(folder: Path) -> int:
    if not folder.is_dir():
        return _say("logs-restore-test", "The folder in LOG_ARCHIVE_DIR does not exist.")
    found = restore_test(folder)
    for problem in found:
        print(f"logs-restore-test: {problem}", file=sys.stderr)
    if found:
        return 2
    weeks = [p for p in folder.iterdir() if p.is_dir() and WEEK.fullmatch(p.name)]
    files = sum(len(list(p.glob("*.jsonl"))) for p in weeks)
    print(f"logs-restore-test: {len(weeks)} week{'s' * (len(weeks) != 1)}, {files} files: "
          "each matches its hash and every line follows the event format.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
