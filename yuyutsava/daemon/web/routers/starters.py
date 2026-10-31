"""The chat home's headline and conversation starters.

Answers at once from what is cached. Calling it is also what keeps that fresh:
there is no timer, so a model call only happens when someone opens the home.
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends

from yuyutsava.daemon.web.deps import get_starter_service
from yuyutsava.daemon.web.schemas.starters import StartersOut

router = APIRouter(tags=["starters"])


@router.get(
    "/starters",
    response_model=StartersOut,
    summary="The chat home's headline and things to ask",
)
async def get_starters(service=Depends(get_starter_service)) -> StartersOut:
    return StartersOut(**asdict(await service.current()))
