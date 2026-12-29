"""The two things worth knowing about a PDF before sending it: its pages, and a lock.

Read straight from the file's structure, so no PDF library is needed for it.
"""

from __future__ import annotations

import re
import zlib
from pathlib import Path

_PAGES = re.compile(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)|/Count\s+(\d+)[^>]*?/Type\s*/Pages\b")
_PAGE = re.compile(rb"/Type\s*/Page\b")
_PACKED = re.compile(rb"/Type\s*/ObjStm\b.*?stream\r?\n(.*?)endstream", re.DOTALL)


def _unpacked(data: bytes) -> list[bytes]:
    """The object streams, where newer PDFs keep their page tree compressed."""
    out = []
    for packed in _PACKED.finditer(data):
        try:
            out.append(zlib.decompressobj().decompress(packed.group(1)))
        except zlib.error:
            continue
    return out


def page_count(path: Path) -> int:
    """How many pages the PDF at *path* has; at least 1, as near as its structure says."""
    data = path.read_bytes()
    parts = [data, *_unpacked(data)]
    counts = [int(a or b) for part in parts for a, b in _PAGES.findall(part)]
    return max(counts, default=0) or max(1, sum(len(_PAGE.findall(part)) for part in parts))


def is_locked(path: Path) -> bool:
    """Whether the PDF at *path* is protected, which models refuse."""
    return b"/Encrypt" in path.read_bytes()


__all__ = ["is_locked", "page_count"]
