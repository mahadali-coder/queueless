import sqlite3
from datetime import UTC, datetime

from fastapi import HTTPException, Request, Response

from app.core.cookies import clear_cookie, set_cookie
from app.modules.queues import accounts, game
from app.modules.queues.database import with_database
from app.modules.queues.models import (
    AccountResult,
    Credentials,
    HistoryItem,
    LoginIn,
    Profile,
    RecoverIn,
)

# The routes are registered by routes.py, on its one router (/queues/auth/...).
MAX_AGE = int(accounts.SESSION_LIFETIME.total_seconds())


def sign_in(request: Request, response: Response, token: str) -> None:
    set_cookie(response, request.app.state.settings, accounts.SESSION_COOKIE, token, MAX_AGE)


def signup(body: Credentials, request: Request, response: Response) -> AccountResult:
    def work(db: sqlite3.Connection) -> tuple[str, AccountResult] | None:
        now = datetime.now(UTC)
        user = accounts.create_user(db, body.username, body.password, now)
        if user is None:
            return None
        code = accounts.issue_recovery_code(db, user.id)
        token = accounts.start_session(db, user.id, now)
        return token, AccountResult(profile=game.profile(db, user, now), recovery_code=code)

    found = with_database(request, work)
    if found is None:
        raise HTTPException(status_code=409, detail="That username is taken")
    sign_in(request, response, found[0])
    return found[1]


def login(body: LoginIn, request: Request, response: Response) -> Profile:
    def work(db: sqlite3.Connection) -> tuple[str, Profile] | str:
        now = datetime.now(UTC)
        outcome = accounts.login(db, body.username, body.password, now)
        if isinstance(outcome, str):
            return outcome
        return accounts.start_session(db, outcome.id, now), game.profile(db, outcome, now)

    found = with_database(request, work)
    if found == "locked":
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in a few minutes")
    if isinstance(found, str):
        raise HTTPException(status_code=401, detail="Wrong username or password")
    sign_in(request, response, found[0])
    return found[1]


def logout(request: Request) -> Response:
    # Only our own pages send this header: another site cannot, so it cannot sign a person out.
    if request.headers.get("x-queueless") != "1":
        raise HTTPException(status_code=403, detail="Missing header")
    token = request.cookies.get(accounts.SESSION_COOKIE)
    with_database(request, lambda db: accounts.end_session(db, token))
    done = Response(status_code=204)
    clear_cookie(done, request.app.state.settings, accounts.SESSION_COOKIE)
    return done


def me(request: Request) -> Profile:
    now = datetime.now(UTC)
    token = request.cookies.get(accounts.SESSION_COOKIE)

    def work(db: sqlite3.Connection) -> Profile | None:
        user = accounts.user_for_token(db, token, now)
        return None if user is None else game.profile(db, user, now)

    found = with_database(request, work)
    if found is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    return found


def history(request: Request) -> list[HistoryItem]:
    now = datetime.now(UTC)
    token = request.cookies.get(accounts.SESSION_COOKIE)

    def work(db: sqlite3.Connection) -> list[HistoryItem] | None:
        user = accounts.user_for_token(db, token, now)
        return None if user is None else game.history(db, user)

    found = with_database(request, work)
    if found is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    return found


def recover(body: RecoverIn, request: Request, response: Response) -> AccountResult:
    def work(db: sqlite3.Connection) -> tuple[str, AccountResult] | str:
        now = datetime.now(UTC)
        outcome = accounts.recover(db, body.username, body.recovery_code, body.new_password, now)
        if isinstance(outcome, str):
            return outcome
        user, code = outcome
        token = accounts.start_session(db, user.id, now)
        return token, AccountResult(profile=game.profile(db, user, now), recovery_code=code)

    found = with_database(request, work)
    if found == "locked":
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in a few minutes")
    if isinstance(found, str):
        raise HTTPException(status_code=401, detail="Wrong username or recovery code")
    sign_in(request, response, found[0])
    return found[1]
