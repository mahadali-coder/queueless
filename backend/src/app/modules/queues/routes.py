import sqlite3
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request

from app.modules.queues import accounts, auth_routes, game, insights, service, shuttle
from app.modules.queues.database import with_database
from app.modules.queues.models import (
    Category,
    CategoryInsight,
    LeaderboardEntry,
    LeastBusy,
    LocationStatus,
    NextShuttle,
    Pattern,
    ReportIn,
    ReportResult,
)

router = APIRouter(prefix="/queues")
router.add_api_route("/auth/signup", auth_routes.signup, methods=["POST"], status_code=201)
router.add_api_route("/auth/login", auth_routes.login, methods=["POST"])
router.add_api_route("/auth/recover", auth_routes.recover, methods=["POST"])
router.add_api_route("/auth/logout", auth_routes.logout, methods=["POST"], status_code=204)
router.add_api_route("/auth/me", auth_routes.me, methods=["GET"])
router.add_api_route("/auth/history", auth_routes.history, methods=["GET"])


@router.get("/locations")
def locations(request: Request, category: Category | None = None) -> list[LocationStatus]:
    return with_database(
        request, lambda db: service.list_locations(db, datetime.now(UTC), category)
    )


@router.post("/locations/{id}/reports", status_code=201)
def report(id: int, body: ReportIn, request: Request) -> ReportResult:
    now = datetime.now(UTC)
    token = request.cookies.get(accounts.SESSION_COOKIE)

    def work(db: sqlite3.Connection) -> ReportResult | game.Limited | None:
        user = accounts.user_for_token(db, token, now)
        if user is None:
            raise HTTPException(status_code=401, detail="Sign in to report")
        return game.record_report(db, user, id, body.level, now, body.wait_minutes)

    found = with_database(request, work)
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown location")
    if isinstance(found, game.Limited):
        raise HTTPException(
            status_code=429, detail="You reported this place a moment ago",
            headers={"Retry-After": str(found.seconds)},
        )
    return found


@router.get("/least-busy")
def least_busy(request: Request, category: Category | None = None) -> LeastBusy:
    found = with_database(request, lambda db: service.least_busy(db, datetime.now(UTC), category))
    return LeastBusy(location=found)


@router.get("/locations/{id}/pattern")
def location_pattern(id: int, request: Request) -> Pattern:
    found = with_database(request, lambda db: service.pattern(db, id, datetime.now(UTC)))
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown location")
    return found


@router.get("/next-shuttles")
def next_shuttles(request: Request) -> list[NextShuttle]:
    return with_database(request, lambda db: shuttle.next_shuttles(db, datetime.now(UTC)))


@router.get("/leaderboard")
def leaderboard(
    request: Request, period: Literal["week", "all"] = "week"
) -> list[LeaderboardEntry]:
    return with_database(request, lambda db: game.leaderboard(db, period, datetime.now(UTC)))


@router.get("/insights")
def category_insights(request: Request) -> list[CategoryInsight]:
    return with_database(request, lambda db: insights.insights(db, datetime.now(UTC)))
