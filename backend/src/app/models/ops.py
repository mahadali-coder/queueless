from pydantic import BaseModel


class AlertRow(BaseModel):
    name: str
    count: int
    first_at: str
    last_at: str


class ErrorRow(BaseModel):
    # The key is `error:<ErrorType>:<METHOD> <route template>`: no message, no path values.
    key: str
    count: int
    first_at: str
    last_at: str
    release: str


class Feedback(BaseModel):
    # The deployed commit's first 12 characters, or "dev".
    release: str
    # When the deploy host last backed up the database, and last copied a backup off the host.
    # None when unknown.
    last_backup_at: str | None
    last_offsite_at: str | None
    # The log tool's alerts as counted here, the time of the last heartbeat alert, and the free
    # bytes on the database's disk. None when unknown.
    alerts: list[AlertRow]
    observe_heartbeat_at: str | None
    disk_free_bytes: int | None
    # Unhandled errors by key, newest first (at most 200).
    errors: list[ErrorRow]
