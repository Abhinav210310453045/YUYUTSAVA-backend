"""What a memory is, and the contract every memory store meets.

Finding memories (by meaning or by words, duplicates, backfill) lives in
:mod:`yuyutsava.retrieval` and is shared with the skills store. This module keeps
only *memory policy*: the valid kinds and the public ``MemoryStore``/``MemoryHit``
surface the rest of the system depends on.

Write contract: ``add`` never raises out to agent code paths *for embedding
failures* — a memory row without an embedding is still found by its words and
strictly better than a lost memory. Database failures do raise; callers on
hot paths (compaction, orchestrator loop) wrap in try/except.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from ulid import ULID

logger = logging.getLogger("yuyutsava.memory.store")

VALID_KINDS = ("task_outcome", "summary", "fact", "preference")

#: Kinds a person or the agent states on purpose. The rest are written by code.
TOLD_KINDS = ("fact", "preference")


def mint_memory_id() -> str:
    return f"mem_{ULID()}"


@dataclass(frozen=True)
class MemoryHit:
    memory_id: str
    kind: str
    text: str
    score: float  # cosine similarity in [0,1]; 0.0 when found by words


class MemoryStore(ABC):
    @abstractmethod
    async def add(
        self,
        *,
        kind: str,
        text: str,
        source_thread_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        search_words: str = "",
        replaces: str | None = None,
    ) -> str:
        """Store one memory; returns its id.

        ``search_words`` are other words people would look for it with.
        ``replaces`` is the id of a memory this one takes the place of.
        """

    @abstractmethod
    async def similar(self, text: str, kind: str, limit: int = 3) -> list[MemoryHit]:
        """Memories about the same thing as ``text``: a copy, or what it updates."""

    @abstractmethod
    async def search(
        self, query: str, k: int = 5, kinds: tuple[str, ...] | None = None
    ) -> list[MemoryHit]:
        """Top-k most relevant memories for ``query``."""
