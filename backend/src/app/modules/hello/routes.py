from typing import Annotated

from fastapi import APIRouter, Query

from app.modules.hello.models import HelloResponse
from app.modules.hello.service import greeting

router = APIRouter()


@router.get("/hello")
def hello(name: Annotated[str | None, Query(max_length=80)] = None) -> HelloResponse:
    return HelloResponse(message=greeting(name))
