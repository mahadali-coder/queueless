from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["dining", "markets", "study", "sports", "services", "shuttle"]
Kind = Literal["queue", "crowd"]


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
    report_count: int
    last_report_at: str | None


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Annotated[int, Field(strict=True, ge=1, le=4)]


class LeastBusy(BaseModel):
    location: LocationStatus | None
