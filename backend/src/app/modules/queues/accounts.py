"""Accounts: a nickname and a password, nothing else. The password is kept only as a salted scrypt
hash and a session only as the SHA-256 of its random token."""
import hashlib
import hmac
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Literal

from app.services.errors import stamp

SESSION_COOKIE = "queueless_session"
SESSION_LIFETIME = timedelta(days=30)
LOCK_AFTER = 5  # failed attempts for a name ...
LOCK_WINDOW = timedelta(minutes=15)  # ... within this time lock it
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
HASHING_AT_ONCE = 4  # each hash needs 16 MiB and a core: more at once would only starve the host
_HASHING = threading.BoundedSemaphore(HASHING_AT_ONCE)


@dataclass(frozen=True)
class User:
    id: int
    username: str


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    with _HASHING:
        digest = hashlib.scrypt(
            password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32
        )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """False for a wrong password and for a stored value that is not a hash of ours."""
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt, expected = bytes.fromhex(parts[4]), bytes.fromhex(parts[5])
        with _HASHING:
            digest = hashlib.scrypt(
                password.encode(), salt=salt, n=n, r=r, p=p, dklen=len(expected)
            )
    except (ValueError, OverflowError):
        return False
    return hmac.compare_digest(digest, expected)


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    """Checked when a name is unknown, so an unknown name takes as long as a wrong password."""
    return hash_password("a password nobody uses")


def create_user(
    conn: sqlite3.Connection, username: str, password: str, now: datetime
) -> User | None:
    """The new user, or None when the name is taken (in any letter case)."""
    try:
        made = conn.execute(
            "INSERT INTO users (username, username_key, password_hash, created_at) "
            "VALUES (?, ?, ?, ?)",
            (username, username.lower(), hash_password(password), stamp(now)),
        )
    except sqlite3.IntegrityError:
        return None
    return User(int(made.lastrowid or 0), username)


def login(
    conn: sqlite3.Connection, username: str, password: str, now: datetime
) -> User | Literal["bad", "locked"]:
    """The user, "bad" for an unknown name or a wrong password (the same answer), or "locked" after
    5 failed attempts for the name within 15 minutes. An attempt is counted from the moment it
    starts (one write transaction takes its place before any hashing), so attempts sent at the same
    time cannot get past the limit; a right password gives its place back. An attempt while
    locked is not counted."""
    key = username.lower()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "DELETE FROM login_failures WHERE created_at < ?", (stamp(now - LOCK_WINDOW),)
        )
        failures = conn.execute(
            "SELECT COUNT(*) FROM login_failures WHERE username_key = ?", (key,)
        ).fetchone()[0]
        if failures >= LOCK_AFTER:
            conn.execute("COMMIT")
            return "locked"
        place = conn.execute(
            "INSERT INTO login_failures (username_key, created_at) VALUES (?, ?)", (key, stamp(now))
        ).lastrowid
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    row = conn.execute(
        "SELECT id, username, password_hash FROM users WHERE username_key = ?", (key,)
    ).fetchone()
    right = verify_password(password, row["password_hash"] if row else dummy_hash())
    if row is None or not right:
        return "bad"
    conn.execute("DELETE FROM login_failures WHERE id = ?", (place,))
    return User(int(row["id"]), str(row["username"]))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(conn: sqlite3.Connection, user_id: int, now: datetime) -> str:
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (stamp(now),))
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (_digest(token), user_id, stamp(now), stamp(now + SESSION_LIFETIME)),
    )
    return token


def user_for_token(conn: sqlite3.Connection, token: str | None, now: datetime) -> User | None:
    if not token:
        return None
    row = conn.execute(
        "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?",
        (_digest(token), stamp(now)),
    ).fetchone()
    return None if row is None else User(int(row["id"]), str(row["username"]))


def end_session(conn: sqlite3.Connection, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))
