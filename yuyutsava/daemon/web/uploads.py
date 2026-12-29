"""Writing an uploaded file to disk without holding it in memory."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import HTTPException, UploadFile

_CHUNK = 1024 * 1024


def size_label(size: int) -> str:
    """*size* bytes as a person reads them: ``50 MB``, ``2 GB``."""
    mb = size // _CHUNK
    return f"{mb // 1024} GB" if mb >= 1024 else f"{mb} MB"


async def save_upload(dest: Path, file: UploadFile, most: int) -> int:
    """Copy *file* to *dest*, up to *most* bytes; its size.

    A larger one answers 413. The caller deletes *dest* on any failure.
    """
    total = 0
    out = await asyncio.to_thread(dest.open, "wb")
    try:
        while chunk := await file.read(_CHUNK):
            total += len(chunk)
            if total > most:
                raise HTTPException(
                    status_code=413,
                    detail=f"This file is over {size_label(most)}, the most that can be added.",
                )
            await asyncio.to_thread(out.write, chunk)
    finally:
        await asyncio.to_thread(out.close)
    return total


__all__ = ["save_upload", "size_label"]
