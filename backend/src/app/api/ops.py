from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from app.core.db import open_existing
from app.core.settings import Settings
from app.models.ops import Feedback
from app.services import ops

router = APIRouter(prefix="/ops")


def settings_of(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def read_feedback_now(settings: Settings) -> Feedback:
    conn = open_existing(settings)
    try:
        return ops.feedback(conn, settings)
    finally:
        conn.close()


def count_alert(settings: Settings, name: str) -> None:
    conn = open_existing(settings)
    try:
        ops.record(conn, name)
    finally:
        conn.close()


@router.get("/feedback")
def read_feedback(
    request: Request, authorization: Annotated[str | None, Header()] = None
) -> Feedback:
    """Errors, alerts, backup times and free disk for the watch. Read only; its own bearer token,
    which opens no other route. While FEEDBACK_READ_TOKEN is empty every call is refused."""
    settings = settings_of(request)
    if not ops.token_matches(authorization, settings.feedback_read_token):
        raise HTTPException(status_code=401, detail="Not signed in")
    return read_feedback_now(settings)


async def body_of(request: Request) -> bytes | None:
    """The body, or None when it is over 1 KB (by its length, or by what is read)."""
    told = request.headers.get("content-length", "")
    if told.isdigit() and int(told) > ops.MAX_BODY:
        return None
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > ops.MAX_BODY:
            return None
    return body


@router.post("/alerts", status_code=204)
async def receive_alert(
    request: Request, authorization: Annotated[str | None, Header()] = None
) -> Response:
    """One call of one of the log tool's alerts. Order: size (413), token (401, not counted),
    then the name. Only the backend answers it: the frontend proxy does not forward it."""
    if ops.FORWARD_HEADER in request.headers:
        # A spelling of the path got through the frontend proxy. The log tool calls the backend
        # directly, so its call never carries this header.
        raise HTTPException(status_code=404, detail="Not Found")
    body = await body_of(request)
    if body is None:
        raise HTTPException(status_code=413, detail="Too large")
    settings = settings_of(request)
    if not ops.token_matches(authorization, settings.observe_alert_token):
        raise HTTPException(status_code=401, detail="Not signed in")
    name = ops.alert_name(body)
    await run_in_threadpool(count_alert, settings, name or ops.UNKNOWN)
    if name is None:
        raise HTTPException(status_code=400, detail="Unknown alert")
    return Response(status_code=204)
