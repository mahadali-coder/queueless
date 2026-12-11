"""The modules the app serves."""

from fastapi import APIRouter

# A module is one import line here and one line in the list below.
from app.modules.hello import routes as hello
from app.modules.queues import routes as queues


def routers() -> list[APIRouter]:
    return [
        hello.router,
        queues.router,
    ]
