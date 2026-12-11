"""The modules the app serves."""

from fastapi import APIRouter

# A module is one import line here and one line in the list below.
from app.modules.hello import routes as hello


def routers() -> list[APIRouter]:
    return [
        hello.router,
    ]
