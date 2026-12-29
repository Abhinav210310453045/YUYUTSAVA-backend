"""The files a conversation frame names, turned into what a message keeps of them."""

from __future__ import annotations

import asyncio
from typing import Any

from yuyutsava.attachments.store import attachment_store
from yuyutsava.llm.quirks.attached_files import FilePointer


class FileGone(Exception):
    """A frame named an upload that is no longer there."""


def files_named(msg: dict[str, Any]) -> dict[str, str]:
    """A frame's ``files``: the id of each upload, with the name it was given."""
    return {
        str(item.get("id") or ""): str(item.get("name") or "")
        for item in msg.get("files") or ()
        if isinstance(item, dict)
    }


async def files_sent(thread_id: str, names: dict[str, str]) -> tuple[FilePointer, ...]:
    """The uploads in *names*, from now on used by the chat *thread_id*."""
    if not names:
        return ()
    found = await asyncio.to_thread(attachment_store().send, thread_id, list(names))
    if len(found) < len(names):
        raise FileGone("A file you attached is gone. Attach it again.")
    return tuple(file.pointer(names[file.id]) for file in found)


__all__ = ["FileGone", "files_named", "files_sent"]
