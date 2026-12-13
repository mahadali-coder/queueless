from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["dining", "markets", "study", "sports", "services", "shuttle"]
Kind = Literal["queue", "crowd"]
Trend = Literal["busier", "quieter", "steady"]
Confidence = Literal["none", "low", "mixed", "good"]


class LocationStatus(BaseModel):
    """A campus place and how busy it is now: the last 30 minutes of reports."""

    id: int
    name: str
    category: Category
    kind: Kind
    building: str | None
    note: str | None
    info_url: str | None
    level: int | None  # 1 to 4, the recent average rounded half up; None without recent reports
    trend: Trend | None  # the last 10 minutes against the 20 before; None without both
    confidence: Confidence  # none: no report; low: one; mixed: they disagree by 2 levels or more
    wait_minutes: int | None  # the median of the recent reports that gave one
    report_count: int
    last_report_at: str | None


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Annotated[int, Field(strict=True, ge=1, le=4)]
    wait_minutes: Annotated[int, Field(strict=True, ge=0, le=180)] | None = None


class LeastBusy(BaseModel):
    location: LocationStatus | None


class PatternHour(BaseModel):
    hour: int  # 0 to 23, in Istanbul time
    average: float | None  # the average level of the last 28 days in that hour, 2 decimals
    report_count: int


class Pattern(BaseModel):
    location_id: int
    now_hour: int  # the hour it is now in Istanbul
    hours: list[PatternHour]


class NextShuttle(BaseModel):
    location_id: int
    next: str | None  # HH:MM
    minutes: int | None  # whole minutes to it


Reason = Literal["report", "scout", "first_of_day", "daily_goal"]
LevelName = Literal["newcomer", "helper", "regular", "hero", "legend"]
BadgeId = Literal[
    "first_report", "scout", "early_bird", "lunch_rush", "explorer", "streak_3", "streak_7",
    "reports_50",
]


class Credentials(BaseModel):
    """A new account: a nickname and a password. Nothing else is asked."""

    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{3,20}$")]
    password: Annotated[str, Field(min_length=8, max_length=72)]


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, Field(max_length=64)]
    password: Annotated[str, Field(max_length=128)]


class Badge(BaseModel):
    id: BadgeId
    earned: bool


class Profile(BaseModel):
    username: str
    points: int
    level: LevelName
    next_level: LevelName | None
    points_to_next: int | None
    streak: int
    reports: int
    badges: list[Badge]
    today_places: int  # the different places reported today (Istanbul)
    daily_goal: int  # how many different places earn the daily bonus


class Earned(BaseModel):
    points: int
    reasons: list[Reason]


class ReportResult(BaseModel):
    location: LocationStatus
    earned: Earned
    profile: Profile


class LeaderboardEntry(BaseModel):
    rank: int
    username: str
    level: LevelName
    points: int


class CategoryInsight(BaseModel):
    category: Category
    hours: list[PatternHour]
    busiest_hour: int | None
    quietest_hour: int | None


class HistoryItem(BaseModel):
    """One contribution of a user. It never holds the level that was reported."""

    location_id: int
    name: str
    category: Category
    points: int
    created_at: str


class RecoverIn(BaseModel):
    """The code of a lost password, and the new password."""

    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, Field(max_length=64)]
    recovery_code: Annotated[str, Field(max_length=64)]
    new_password: Annotated[str, Field(min_length=8, max_length=72)]


class AccountResult(BaseModel):
    """A new account or a recovered one: the profile, and the recovery code, shown only once."""

    profile: Profile
    recovery_code: str
