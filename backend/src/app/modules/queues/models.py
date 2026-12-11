from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["dining", "markets", "study", "sports", "services", "shuttle"]
Kind = Literal["queue", "crowd"]
Trend = Literal["busier", "quieter", "steady"]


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
    report_count: int
    last_report_at: str | None


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Annotated[int, Field(strict=True, ge=1, le=4)]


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
