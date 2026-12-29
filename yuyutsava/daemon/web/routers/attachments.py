"""Files put on a message before it is sent: uploading, following and removing one.

An upload answers as soon as the bytes are here. Making a large file fit a model then
goes on by itself, and ``GET /attachments/{id}`` says how far it is. The message is sent
on ``/ws/converse`` with the ids.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import os
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from yuyutsava.attachments.store import MAX_ATTACHMENT_BYTES, Attachment, attachment_store
from yuyutsava.daemon.web.uploads import save_upload, size_label
from yuyutsava.llm.media import IMAGE

logger = logging.getLogger("yuyutsava.daemon.web.routers.attachments")

router = APIRouter(tags=["attachments"])

#: Files made to fit at once. Each is a process of its own that can fill a core.
_AT_ONCE = 3
_working: set[asyncio.Task[None]] = set()


def _wire(file: Attachment) -> dict[str, Any]:
    known = file.model_dump(
        include={
            "id",
            "name",
            "size",
            "state",
            "problem",
            "kind",
            "sent_size",
            "tokens",
            "seconds",
            "pages",
        }
    )
    return {**known, "progress": attachment_store().progress(file.id)}


async def _prepare(attachment_id: str, turn: asyncio.Semaphore) -> None:
    async with turn:
        try:
            await asyncio.to_thread(attachment_store().prepare, attachment_id)
        except KeyError:
            logger.debug("attachment %s was removed before it was ready", attachment_id)


def _turns(request: Request) -> asyncio.Semaphore:
    """This app's queue for making files fit; made on its own event loop."""
    state = request.app.state
    if not hasattr(state, "attachment_turns"):
        state.attachment_turns = asyncio.Semaphore(_AT_ONCE)
    return state.attachment_turns


@router.post("/attachments", status_code=201, summary="Upload a file for a message")
async def upload(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    store = attachment_store()
    free = await asyncio.to_thread(store.room)
    if (file.size or 0) * 2 > free:  # the original and a copy
        raise HTTPException(
            status_code=507, detail=f"Not enough space on this disk: {size_label(free)} left."
        )
    path = await asyncio.to_thread(store.incoming)
    try:
        await save_upload(path, file, MAX_ATTACHMENT_BYTES)
        added = await asyncio.to_thread(store.add, path, file.filename)
    finally:
        await asyncio.to_thread(path.unlink, True)  # add() has moved it when all went well
    if added.state == "working":
        task = asyncio.create_task(_prepare(added.id, _turns(request)))
        _working.add(task)
        task.add_done_callback(_working.discard)
    return _wire(added)


async def _found(attachment_id: str) -> Attachment:
    try:
        return await asyncio.to_thread(attachment_store().get, attachment_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="This file is gone.") from exc


@router.get("/attachments/{attachment_id}", summary="How far an upload is")
async def attachment(attachment_id: str) -> dict[str, Any]:
    return _wire(await _found(attachment_id))


@router.get("/attachments/{attachment_id}/file", summary="Serve an attached file")
async def attachment_file(
    attachment_id: str,
    download: bool = Query(False, description="The original, as a download"),
    copy: bool = Query(False, description="The copy a model is sent, which any window can play"),
) -> FileResponse:
    """The file to show. For a picture that is the copy sent, which any window can draw."""
    file = await _found(attachment_id)
    path = file.sent if (copy or file.kind == IMAGE) and not download else file.path
    if file.state != "ready" or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="This file is gone.")
    mime = file.mime if path == file.sent else mimetypes.guess_type(path)[0]
    return FileResponse(
        path,
        media_type=mime or "application/octet-stream",
        filename=file.name if download else None,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete("/attachments/{attachment_id}", status_code=204, summary="Remove an unsent file")
async def remove(attachment_id: str) -> None:
    await _found(attachment_id)
    await asyncio.to_thread(attachment_store().remove, attachment_id)
