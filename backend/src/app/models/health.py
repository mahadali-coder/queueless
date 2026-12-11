from typing import Literal

from pydantic import BaseModel


class LiveResponse(BaseModel):
    status: Literal["ok"]
    # The deployed commit's first 12 characters (the RELEASE setting), or "dev".
    release: str


class ReadyResponse(BaseModel):
    status: Literal["ok", "failed"]
    release: str
    checks: dict[Literal["database", "migrations"], Literal["ok", "failed"]]
