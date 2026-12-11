import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.core.migrations import (
    MIGRATIONS,
    Migration,
    MigrationError,
    apply,
    expand_only_problems,
    load,
    pending,
)

SOURCE = Path(__file__).resolve().parents[1] / "src"


def write(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


OPENED: list[sqlite3.Connection] = []


@pytest.fixture(autouse=True)
def close_the_databases() -> Iterator[None]:
    yield
    while OPENED:
        OPENED.pop().close()


def database(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    OPENED.append(conn)
    return conn


def tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def ledger(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    return conn.execute("SELECT number, name FROM schema_migrations ORDER BY number").fetchall()


TWO = {
    "0001_notes.sql": "CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL);\n",
    "0002_note_owner.sql": "-- who wrote it\nALTER TABLE notes ADD COLUMN owner TEXT;\n"
    "INSERT INTO notes (body) VALUES ('first; with a semicolon');\n",
}


# spec: PLAT-12
def test_migrations_apply_in_order_once(tmp_path: Path) -> None:
    migrations = load(write(tmp_path / "m", TWO))
    assert [m.number for m in migrations] == [1, 2]
    conn = database(tmp_path / "app.db")
    assert pending(conn, migrations) == [1, 2]
    assert apply(conn, migrations) == [1, 2]
    assert apply(conn, migrations) == []
    assert pending(conn, migrations) == []
    assert ledger(conn) == [(1, "0001_notes.sql"), (2, "0002_note_owner.sql")]
    assert conn.execute("SELECT body, owner FROM notes").fetchall() == [
        ("first; with a semicolon", None)
    ]


# spec: PLAT-15
def test_the_ledger_keeps_the_hash_and_the_time(tmp_path: Path) -> None:
    migrations = load(write(tmp_path / "m", TWO))
    conn = database(tmp_path / "app.db")
    apply(conn, migrations)
    sha, applied_at = conn.execute(
        "SELECT sha256, applied_at FROM schema_migrations WHERE number = 1"
    ).fetchone()
    assert sha == migrations[0].sha256 and len(sha) == 64
    assert applied_at.endswith("+00:00")


# spec: PLAT-11
def test_changed_applied_migration_stops_the_start(tmp_path: Path) -> None:
    folder = write(tmp_path / "m", TWO)
    conn = database(tmp_path / "app.db")
    apply(conn, load(folder))
    write(folder, {"0001_notes.sql": "CREATE TABLE notes (id INTEGER PRIMARY KEY);\n"})
    with pytest.raises(MigrationError, match="0001_notes.sql"):
        apply(conn, load(folder))


# spec: PLAT-14
def test_unknown_newer_ledger_rows_are_ignored(tmp_path: Path) -> None:
    """An older release, after --undo, starts on a database a newer release migrated."""
    folder = write(tmp_path / "m", TWO)
    conn = database(tmp_path / "app.db")
    apply(conn, load(folder))
    (folder / "0002_note_owner.sql").unlink()
    older = load(folder)
    assert apply(conn, older) == []
    assert pending(conn, older) == []
    assert [number for number, _ in ledger(conn)] == [1, 2]


# spec: PLAT-12
def test_failed_migration_leaves_nothing(tmp_path: Path) -> None:
    folder = write(
        tmp_path / "m",
        {
            "0001_notes.sql": TWO["0001_notes.sql"],
            "0002_broken.sql": "CREATE TABLE tags (id INTEGER PRIMARY KEY);\n"
            "INSERT INTO no_such_table (x) VALUES (1);\n",
        },
    )
    conn = database(tmp_path / "app.db")
    with pytest.raises(MigrationError, match="0002_broken.sql"):
        apply(conn, load(folder))
    assert not conn.in_transaction
    assert "tags" not in tables(conn)
    assert "notes" not in tables(conn)
    assert pending(conn, load(folder)) == [1, 2]


# spec: PLAT-12
def test_a_failed_migration_after_an_applied_one_keeps_the_applied_one(tmp_path: Path) -> None:
    folder = write(tmp_path / "m", {"0001_notes.sql": TWO["0001_notes.sql"]})
    conn = database(tmp_path / "app.db")
    apply(conn, load(folder))
    write(folder, {"0002_broken.sql": "CREATE TABLE tags (id INTEGER);\nNOT SQL;\n"})
    with pytest.raises(MigrationError, match="0002_broken.sql"):
        apply(conn, load(folder))
    assert "tags" not in tables(conn) and "notes" in tables(conn)
    assert [number for number, _ in ledger(conn)] == [1]


APPLY_ONCE = """
import json, sqlite3, sys
from pathlib import Path
from app.core.migrations import apply, load
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute("PRAGMA busy_timeout = 5000")
print(json.dumps(apply(conn, load(Path(sys.argv[2])))))
"""


# spec: PLAT-13
def test_two_processes_apply_once(tmp_path: Path) -> None:
    folder = write(
        tmp_path / "m",
        {
            "0001_notes.sql": TWO["0001_notes.sql"],
            "0002_seed.sql": "INSERT INTO notes (body) VALUES ('seed');\n",
        },
    )
    path = tmp_path / "app.db"
    env = {**os.environ, "PYTHONPATH": str(SOURCE)}
    command = [sys.executable, "-c", APPLY_ONCE, str(path), str(folder)]
    runs = [
        subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        for _ in range(2)
    ]
    answers: list[list[int]] = []
    for run in runs:
        out, err = run.communicate(timeout=60)
        assert run.returncode == 0, err.decode()
        answers.append(json.loads(out))
    assert sorted(answers) == [[], [1, 2]]
    conn = database(path)
    assert conn.execute("SELECT count(*) FROM notes").fetchone() == (1,)
    assert [number for number, _ in ledger(conn)] == [1, 2]


# spec: PLAT-16
def test_file_names_and_numbers(tmp_path: Path) -> None:
    for bad in ("1_short.sql", "0001_Upper.sql", "0001-dash.sql", "0001_notes.txt", "notes.sql"):
        folder = write(tmp_path / bad, {bad: "CREATE TABLE x (a);\n"})
        with pytest.raises(MigrationError, match=bad.replace(".", r"\.")):
            load(folder)
    folder = write(tmp_path / "twice", {"0001_a.sql": "", "0001_b.sql": ""})
    with pytest.raises(MigrationError, match="0001"):
        load(folder)
    folder = write(tmp_path / "order", {"0010_c.sql": "", "0002_b.sql": "", ".hidden": ""})
    (folder / "__pycache__").mkdir()
    assert [m.name for m in load(folder)] == ["0002_b.sql", "0010_c.sql"]


# spec: PLAT-16
def test_a_transaction_statement_is_refused_even_in_a_contract_file(tmp_path: Path) -> None:
    """apply() runs all pending files in one transaction: a file may not end or split it."""
    for word in ("BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT s", "RELEASE s"):
        folder = write(
            tmp_path / word.split()[0],
            {"0002_x.sql": f"-- contract: a test\nCREATE TABLE a (x);\n{word};\nDROP TABLE a;\n"},
        )
        with pytest.raises(MigrationError, match=r"0002_x\.sql.*transaction"):
            load(folder)
    trigger = "CREATE TRIGGER t AFTER INSERT ON a BEGIN DELETE FROM a; END;\n"
    assert load(write(tmp_path / "trigger", {"0002_t.sql": trigger}))[0].name == "0002_t.sql"


# spec: PLAT-16
def test_a_file_that_is_not_utf8_is_named(tmp_path: Path) -> None:
    folder = tmp_path / "m"
    folder.mkdir()
    (folder / "0001_x.sql").write_bytes(b"\xff\xfe")
    with pytest.raises(MigrationError, match=r"0001_x\.sql"):
        load(folder)


def one(sql: str, name: str = "0002_x.sql") -> Migration:
    return Migration(number=2, name=name, sql=sql, sha256="0" * 64, contract=None)


ALLOWED = [
    "CREATE TABLE x (a INTEGER)",
    "create table if not exists x (a)",
    "CREATE INDEX x_a ON x (a)",
    "CREATE UNIQUE INDEX IF NOT EXISTS x_a ON x (a)",
    "ALTER TABLE x ADD COLUMN y TEXT",
    "ALTER TABLE x ADD COLUMN y TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE x ADD COLUMN y INTEGER NOT NULL DEFAULT(0)",
    "INSERT INTO x (a) VALUES (1)",
]
REFUSED = [
    "DROP TABLE x",
    "ALTER TABLE x RENAME TO y",
    "ALTER TABLE x DROP COLUMN y",
    "UPDATE x SET y = 1",
    "DELETE FROM x",
    "ALTER TABLE x ADD COLUMN y TEXT NOT NULL",
    "INSERT INTO x (a) VALUES (1) ON CONFLICT (a) DO UPDATE SET a = 2",
]


# spec: PLAT-17
def test_expand_only_allows_and_refuses() -> None:
    for sql in ALLOWED:
        assert expand_only_problems(one(f"-- a note\n{sql};\n\n")) == [], sql
    assert expand_only_problems(one(";\n".join(ALLOWED))) == []
    for sql in REFUSED:
        (problem,) = expand_only_problems(one(f"CREATE TABLE z (a);\n{sql};\n"))
        assert "0002_x.sql" in problem and sql.lower() in problem, sql
    folded = expand_only_problems(one("/* old */ DELETE\n   FROM   x  -- all of it\n"))
    assert folded == ["0002_x.sql: not expand only: delete from x"]


# spec: PLAT-17
def test_contract_file_is_exempt_and_named(tmp_path: Path) -> None:
    folder = write(
        tmp_path / "m",
        {
            "0001_notes.sql": TWO["0001_notes.sql"],
            "0002_drop_notes.sql": "-- contract: the notes moved elsewhere\nDROP TABLE notes;\n",
            "0003_not_first.sql": "\n-- contract: not on the first line\nDROP TABLE x;\n",
        },
    )
    first, second, third = load(folder)
    assert first.contract is None
    assert second.contract == "the notes moved elsewhere"
    assert expand_only_problems(second) == []
    assert third.contract is None and len(expand_only_problems(third)) == 1


# spec: PLAT-17
def test_every_migration_of_the_template_is_expand_only_or_contract() -> None:
    migrations = load()
    assert MIGRATIONS == SOURCE / "app" / "migrations"
    assert [m.name for m in migrations][:1] == ["0001_start.sql"]
    for migration in migrations:
        assert expand_only_problems(migration) == [], migration.name


def test_the_template_migrations_apply(tmp_path: Path) -> None:
    conn = database(tmp_path / "app.db")
    assert apply(conn, load()) == [m.number for m in load()]


# spec: PLAT-18
def test_migrations_imports_only_the_standard_library() -> None:
    """The deployer loads this file alone, by its path: no import of app."""
    text = (SOURCE / "app" / "core" / "migrations.py").read_text(encoding="utf-8")
    assert "import app" not in text and "from app" not in text and "from ." not in text
