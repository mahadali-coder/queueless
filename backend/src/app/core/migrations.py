"""Numbered SQL files, applied at start in order, each recorded in `schema_migrations`.

Standard library only, and no import of `app`: the deployer loads this file alone, by its path,
to check that its own copy of the expand-only rule is the same. See "The database and
migrations" in docs/guides/code-skeleton.md.
"""
import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FILE_FORM = re.compile(r"(\d{4})_[a-z0-9_]{1,60}\.sql")
CONTRACT = re.compile(r"--\s*contract:\s*(\S.*)")
LEDGER = (
    "CREATE TABLE IF NOT EXISTS schema_migrations (number INTEGER PRIMARY KEY, "
    "name TEXT NOT NULL, sha256 TEXT NOT NULL, applied_at TEXT NOT NULL)"
)
COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
# apply() runs all pending files in one transaction, so no file may end or split it.
TRANSACTION = re.compile(r"(begin|commit|end|rollback|savepoint|release)\b.*")
NOT_NULL_WITHOUT_DEFAULT = re.compile(r"(?!.*\bdefault\b).*\bnot null\b.*")
# The expanding forms, on a statement with its case and spaces folded.
EXPANDING = (
    re.compile(r"create table (if not exists )?\S.*"),
    re.compile(r"create (unique )?index (if not exists )?\S.*"),
    re.compile(r"alter table \S+ add column \S.*"),
    re.compile(r"insert into \S.*"),
)


class MigrationError(Exception):
    """A migration file cannot be loaded or applied: the start stops."""


@dataclass(frozen=True)
class Migration:
    number: int
    name: str  # the file name, for example 0001_start.sql
    sql: str
    sha256: str
    contract: str | None  # the reason after `-- contract:` on the first line, or None


def load(folder: Path = MIGRATIONS) -> list[Migration]:
    """Every file of `folder`, sorted by number. A bad name or a repeated number stops."""
    found: dict[int, Migration] = {}
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or path.is_dir():
            continue
        match = FILE_FORM.fullmatch(path.name)
        if not match:
            raise MigrationError(
                f"migration file name {path.name} is not of the form 0001_lowercase_words.sql"
            )
        number = int(match.group(1))
        if number in found:
            raise MigrationError(
                f"migration number {match.group(1)} is used twice: "
                f"{found[number].name} and {path.name}"
            )
        data = path.read_bytes()
        try:
            sql = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise MigrationError(f"migration {path.name} is not UTF-8 text") from error
        if any(TRANSACTION.fullmatch(fold(statement)) for statement in statements(sql)):
            raise MigrationError(
                f"migration {path.name} holds a transaction statement (BEGIN, COMMIT, END, "
                "ROLLBACK, SAVEPOINT or RELEASE): the start applies all pending files in one "
                "transaction"
            )
        contract = CONTRACT.fullmatch(sql.split("\n", 1)[0].strip())
        found[number] = Migration(
            number=number,
            name=path.name,
            sql=sql,
            sha256=hashlib.sha256(data).hexdigest(),
            contract=contract.group(1).strip() if contract else None,
        )
    return [found[number] for number in sorted(found)]


def statements(sql: str) -> list[str]:
    """The statements of a file, each whole (a `;` inside a quoted text does not split)."""
    found: list[str] = []
    buffer = ""
    pieces = sql.split(";")
    for index, piece in enumerate(pieces):
        buffer += piece if index == len(pieces) - 1 else piece + ";"
        if sqlite3.complete_statement(buffer):
            found.append(buffer)
            buffer = ""
    found.append(buffer)
    return [text for text in found if fold(text)]


def fold(statement: str) -> str:
    """A statement without comments, in lower case, with each run of spaces made one space."""
    bare = COMMENTS.sub(" ", statement)
    return " ".join(bare.lower().split()).rstrip(";").strip()


def expand_only_problems(m: Migration) -> list[str]:
    """One line per statement that is not expanding; none for a contract file."""
    if m.contract is not None:
        return []
    problems: list[str] = []
    for statement in statements(m.sql):
        text = fold(statement)
        expanding = any(form.fullmatch(text) for form in EXPANDING)
        if text.startswith("alter table ") and NOT_NULL_WITHOUT_DEFAULT.fullmatch(text):
            expanding = False
        if text.startswith("insert ") and re.search(r"\bdo update\b", text):
            expanding = False  # an upsert changes rows that are there
        if not expanding:
            problems.append(f"{m.name}: not expand only: {text}")
    return problems


def applied_rows(conn: sqlite3.Connection) -> dict[int, str]:
    rows = conn.execute("SELECT number, sha256 FROM schema_migrations").fetchall()
    return {row[0]: row[1] for row in rows}


def apply(conn: sqlite3.Connection, migrations: list[Migration]) -> list[int]:
    """Apply each missing file and its ledger row, all in one transaction. The numbers applied.

    BEGIN IMMEDIATE takes the write lock first, so a second process waits and then finds the
    files applied. Each statement runs with `execute` inside the transaction (`executescript`
    would commit first), so a failed file leaves neither its tables nor its ledger row.
    Ledger rows with a number this release does not have (a newer release's) are ignored.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(LEDGER)
        applied = applied_rows(conn)
        for m in migrations:
            if m.number in applied and applied[m.number] != m.sha256:
                raise MigrationError(
                    f"migration {m.name} was changed after it was applied. Never edit an "
                    "applied migration: add a new one"
                )
        done: list[int] = []
        for m in migrations:
            if m.number in applied:
                continue
            try:
                for statement in statements(m.sql):
                    conn.execute(statement)
            except sqlite3.Error as error:
                raise MigrationError(f"migration {m.name} failed: {error}") from error
            conn.execute(
                "INSERT INTO schema_migrations (number, name, sha256, applied_at) "
                "VALUES (?, ?, ?, ?)",
                (m.number, m.name, m.sha256, datetime.now(UTC).isoformat(timespec="seconds")),
            )
            done.append(m.number)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:  # SQLite may have rolled back already
            conn.execute("ROLLBACK")
        raise
    return done


def pending(conn: sqlite3.Connection, migrations: list[Migration]) -> list[int]:
    """The numbers of this release's files that are not applied yet."""
    has_ledger = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    applied = applied_rows(conn) if has_ledger else {}
    return [m.number for m in migrations if m.number not in applied]
