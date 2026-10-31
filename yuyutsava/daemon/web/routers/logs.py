"""Recent log lines, and runtime log-level control.

Lets the UI read what was logged before its panel opened, and switch the daemon's logging verbosity between DEBUG/INFO/WARNING
without restarting. The chosen level is mirrored onto the ``yuyutsava`` and
``uvicorn`` logger trees and persisted in ``user_prefs`` so it survives a
daemon restart.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from yuyutsava.daemon.web.deps import get_log_bridge, get_store
from yuyutsava.daemon.web.schemas.log import LogLevelIn, LogLevelOut, LogLineOut, LogLinesOut
from yuyutsava.storage.prefs import PrefsStore

router = APIRouter(tags=["logs"])

_ALLOWED = ("DEBUG", "INFO", "WARNING")
_PREF_KEY = "daemon.log_level"


def _current_level_name() -> str:
    return logging.getLevelName(logging.getLogger("yuyutsava").getEffectiveLevel())


@router.get("/logs", response_model=LogLinesOut, summary="Recent daemon log lines")
async def recent_logs(
    limit: int = Query(500, ge=1, le=500),
    level: str | None = Query(None, description="Only this level and above"),
    bridge=Depends(get_log_bridge),
) -> LogLinesOut:
    if bridge is None:
        return LogLinesOut(lines=[])
    return LogLinesOut(
        lines=[LogLineOut(**line) for line in bridge.recent(limit=limit, level=level)]
    )


@router.get("/logs/level", response_model=LogLevelOut, summary="Get current log level")
async def get_log_level() -> LogLevelOut:
    return LogLevelOut(level=_current_level_name())


@router.put("/logs/level", response_model=LogLevelOut, summary="Set log level at runtime")
async def set_log_level(body: LogLevelIn, store=Depends(get_store)) -> LogLevelOut:
    level_name = body.level.upper()
    if level_name not in _ALLOWED:
        raise HTTPException(
            status_code=400,
            detail=f"level must be one of {_ALLOWED}, got {body.level!r}",
        )
    level = getattr(logging, level_name)
    # Apply to live loggers + their handlers so existing StreamHandlers honour it.
    for name in ("yuyutsava", "uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.setLevel(level)
        for h in lg.handlers:
            h.setLevel(level)
    # Persist across restarts.
    await PrefsStore(store).set(_PREF_KEY, level_name)
    return LogLevelOut(level=level_name)
