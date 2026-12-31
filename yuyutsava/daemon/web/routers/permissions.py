"""The saved permissions: what agents may do without asking, and taking it back.

Nothing here allows anything. That happens only in answer to a question, which
shows everything about it.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Request

from yuyutsava.config.execution import ExecutionSettings
from yuyutsava.daemon.web.exceptions import NotFoundError
from yuyutsava.daemon.web.schemas.permissions import (
    LevelIn,
    PermissionFileOut,
    PermissionFolderOut,
    PermissionRuleOut,
    PermissionsOut,
)
from yuyutsava.permissions import Gateway
from yuyutsava.permissions.overview import Listed, overview, rule_words
from yuyutsava.permissions.store import access_store
from yuyutsava.permissions.zones import Verdict, real_path
from yuyutsava.sandbox import status

router = APIRouter(tags=["permissions"])


def _project(request: Request) -> Path:
    return Path(getattr(request.app.state, "workspace", None) or Path.cwd())


def _file_out(item: Listed) -> PermissionFileOut:
    return PermissionFileOut(
        scope=item.scope,
        about=item.about,
        file=str(item.file),
        level=item.level,
        rules=[
            PermissionRuleOut(id=r.id, decision=r.decision, says=rule_words(r), created=r.created)
            for r in item.rules
        ],
        folders=[
            PermissionFolderOut(
                path=f.path, read=f.read is Verdict.ALLOW, change=f.change is Verdict.ALLOW
            )
            for f in item.folders
        ],
        problem=item.problem.why if item.problem else "",
    )


def _read(project: Path) -> PermissionsOut:
    sandbox = status(ExecutionSettings.from_env())
    return PermissionsOut(
        project=real_path(str(project)),
        level=Gateway(project).level(),
        sandboxed=sandbox.ready,
        sandbox=f"{sandbox.says} {sandbox.fix}".strip(),
        files=[_file_out(item) for item in overview(access_store())],
    )


@router.get("/permissions", response_model=PermissionsOut, summary="What agents may do")
async def list_permissions(request: Request) -> PermissionsOut:
    return await asyncio.to_thread(_read, _project(request))


@router.delete(
    "/permissions/{rule_id}", response_model=PermissionsOut, summary="Take one permission back"
)
async def remove_permission(rule_id: str, request: Request) -> PermissionsOut:
    if await asyncio.to_thread(access_store().remove_rule, rule_id) is None:
        raise NotFoundError(f"no permission has the id {rule_id!r}")
    return await asyncio.to_thread(_read, _project(request))


@router.put(
    "/permissions/level",
    response_model=PermissionsOut,
    summary="How much agents may do in this daemon's folder without asking",
)
async def set_level(body: LevelIn, request: Request) -> PermissionsOut:
    project = _project(request)
    store = access_store()
    path = store.project_file(str(project))
    await asyncio.to_thread(store.set_level, path, body.level, about=real_path(str(project)))
    return await asyncio.to_thread(_read, project)
