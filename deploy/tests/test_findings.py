"""The watch's findings file (deploy/watch/findings.py).

`read` writes it and `publish` trusts none of it: a strict schema, at most 256 KB.
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fd = importlib.import_module("deploy.watch.findings")

# A handle, built so that this file holds none.
HANDLE = "@" + "someone"


def sample():
    return fd.Findings(
        version=1, run_at="2026-10-19T09:00:00Z", release="a1b2c3d4e5f6", triage_calls=1,
        items=[
            fd.Finding("health:production", "health", "from-monitor", "fine",
                       "Production does not answer its readiness check", []),
            fd.Finding("observe:slow-request", "alert", "from-monitor", "firing",
                       "The log tool's alert slow-request fired",
                       [("alert", "slow-request"), ("count", 2)]),
            fd.Finding("backup:offsite-old", "backup", "from-monitor", "firing",
                       "The last off-host backup copy is older than 26 hours",
                       [("last off-host copy (UTC)", "none")]),
            fd.Finding("error:KeyError:GET /api/notes/{note_id}", "error", "from-production",
                       "firing", "Error: KeyError in GET /api/notes/{note_id}",
                       [("type", "KeyError"), ("count", 3)], fd.Guess("notes", "a1b2c3d")),
            fd.Finding("error:IndexError:GET /api/reports", "error", "from-production",
                       "firing", "Error: IndexError in GET /api/reports", [("count", 1)],
                       fd.Guess("unknown", None)),
        ],
        disk_free_bytes=12_000_000_000, observe_heartbeat_at="2026-10-19T08:50:00Z",
        last_offsite_at="2026-10-18T02:10:00Z",
        alerts=[fd.AlertSeen("slow-request", 2, "2026-10-19T08:00:00Z",
                             "2026-10-19T08:30:00Z")])


def as_data(f):
    return json.loads(fd.dump(f))


def raw(data):
    return json.dumps(data).encode()


def test_round_trip():
    f = sample()
    assert fd.load(fd.dump(f)) == f
    empty = fd.Findings(1, "2026-10-19T09:00:00Z", None, 0, [], None, None, None, [])
    assert fd.load(fd.dump(empty)) == empty


def test_over_256_kb_is_refused():
    ok = fd.dump(sample())
    assert fd.LIMIT_BYTES == 256 * 1024
    with pytest.raises(fd.FindingsError, match="more than 262144"):
        fd.load(ok + b" " * (256 * 1024 - len(ok) + 1))
    fd.load(ok + b" " * (256 * 1024 - len(ok)))


@pytest.mark.parametrize("where", ["top", "item", "alert", "guess"])
def test_unknown_field_is_refused(where):
    data = as_data(sample())
    target = {"top": data, "item": data["items"][0], "alert": data["alerts"][0],
              "guess": data["items"][3]["guess"]}[where]
    target["extra"] = 1
    with pytest.raises(fd.FindingsError, match="unknown fields"):
        fd.load(raw(data))
    del target["extra"]
    fd.load(raw(data))
    target.pop(next(iter(target)))
    with pytest.raises(fd.FindingsError, match="missing fields"):
        fd.load(raw(data))


def test_triage_calls_and_a_last_offsite_time():
    data = as_data(sample())
    assert data["triage_calls"] == 1 and data["last_offsite_at"] == "2026-10-18T02:10:00Z"
    for bad in (-1, 1.5, "1", True, None):
        with pytest.raises(fd.FindingsError):
            fd.load(raw({**data, "triage_calls": bad}))
    del data["triage_calls"]
    with pytest.raises(fd.FindingsError, match="missing fields"):
        fd.load(raw(data))


def test_error_findings_are_from_production():
    """An error is labelled from-production, every check from-monitor; only an error may
    carry the agent's guess."""
    assert fd.LABEL_OF["error"] == "from-production"
    assert {k: v for k, v in fd.LABEL_OF.items() if k != "error"} == {
        k: "from-monitor" for k in fd.KINDS if k != "error"}
    loaded = fd.load(fd.dump(sample()))
    assert [i.label for i in loaded.items if i.kind == "error"] == ["from-production"] * 2
    assert loaded.items[3].guess == fd.Guess("notes", "a1b2c3d")
    data = as_data(sample())
    data["items"][3]["label"] = "from-monitor"
    with pytest.raises(fd.FindingsError):
        fd.load(raw(data))
    data = as_data(sample())
    data["items"][0]["guess"] = {"area": "notes", "suspect": None}
    with pytest.raises(fd.FindingsError, match="only an error"):
        fd.load(raw(data))


@pytest.mark.parametrize("guess", [
    {"area": "Notes", "suspect": None},
    {"area": "notes", "suspect": "A1B2C3D"},
    {"area": "notes", "suspect": "a1b2c3d4"},
    {"area": "notes", "suspect": 7},
    {"area": "x" * 41, "suspect": None},
    {"area": "notes"},
    "notes",
])
def test_a_bad_guess_is_refused(guess):
    data = as_data(sample())
    data["items"][3]["guess"] = guess
    with pytest.raises(fd.FindingsError):
        fd.load(raw(data))


@pytest.mark.parametrize("change", [
    lambda d: d.update(version=2),
    lambda d: d.update(version=True),
    lambda d: d.update(disk_free_bytes=1.5),
    lambda d: d.update(disk_free_bytes=-1),
    lambda d: d.update(release="bad release!"),
    lambda d: d.update(run_at="yesterday"),
    lambda d: d.update(last_offsite_at="soon"),
    lambda d: d.update(items={}),
    lambda d: d["items"][0].update(kind="secret"),
    lambda d: d["items"][0].update(kind="error"),
    lambda d: d["items"][3].update(kind="health"),
    lambda d: d["items"][0].update(state="maybe"),
    lambda d: d["items"][0].update(label="from-production"),
    lambda d: d["items"][0].update(title=f"Hi {HANDLE} #12"),
    lambda d: d["items"][0].update(title="two\nlines"),
    lambda d: d["items"][0].update(fields=[["count"]]),
    lambda d: d["items"][0].update(fields=[[HANDLE, 1]]),
    lambda d: d["items"][0].update(fields=[["count", [1]]]),
    lambda d: d["items"][0].update(fields=[["count", False]]),
    lambda d: d["items"][0].update(fields=[["n", 1]] * 21),
    lambda d: d["items"][0].update(fields=[["n", "x" * 401]]),
    lambda d: d["items"][1].update(key=d["items"][0]["key"]),
    lambda d: d["alerts"][0].update(name="Not A Name"),
    lambda d: d["alerts"][0].update(count="2"),
])
def test_wrong_types_and_values_are_refused(change):
    data = as_data(sample())
    change(data)
    with pytest.raises(fd.FindingsError):
        fd.load(raw(data))


def test_not_json_is_refused():
    for bad in (b"", b"{", b"\xff\xfe", b"[]", b"null"):
        with pytest.raises(fd.FindingsError):
            fd.load(bad)


@pytest.mark.parametrize("key,ok", [
    ("health:production", True),
    ("deploy:not-live", True),
    ("backup:old", True),
    ("backup:offsite-old", True),
    ("observe:down", True),
    ("observe:slow-request", True),
    ("disk:low", True),
    ("disk:" + "x" * 200, True),
    ("disk:" + "x" * 201, False),
    ("disk:", False),
    ("overflow:2026-10-19", False),
    ("alert:slow-request", False),
    ("report:42", False),
    ("Health:X", False),
    ("health:production\n", False),
    ("health:pro duction", True),     # a space: the error keys hold "METHOD route"
    ("health:pro\tduction", False),
    ("health:café", False),
    ("error:KeyError:GET /api/notes/{note_id}", True),
    ("error:ValueError:POST unmatched", True),
    ("error:Key<b>Error:GET /x", False),
    ("error:KeyError:GET /x\n", False),
    ("health:a-->" + HANDLE + "<!--b", False),
    ("health:a" + HANDLE, False),
])
def test_key_pattern(key, ok):
    data = as_data(sample())
    data["items"] = [data["items"][3 if key.startswith("error:") else 0]]
    data["items"][0]["key"] = key
    if ok:
        assert fd.load(raw(data)).items[0].key == key
    else:
        with pytest.raises(fd.FindingsError):
            fd.load(raw(data))


def test_the_kinds_and_labels():
    assert set(fd.LABEL_OF.values()) == {"from-monitor", "from-production"}
    assert set(fd.KINDS) == {"health", "deploy", "backup", "alert", "observe", "disk", "error"}
