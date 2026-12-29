"""Retrieval protocols — search seams, free of database specifics."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ConversationIndex(Protocol):
    """Recall of a thread's own earlier turns (``TranscriptIndex``)."""

    async def search(self, *args: Any, **kwargs: Any) -> list[Any]: ...


__all__ = ["ConversationIndex"]
