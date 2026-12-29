"""Gives search words to what was saved without any, a little at a time.

Notes the user types, turns of chats that are no longer open and memories code
writes have nobody to suggest other words for them
(:mod:`yuyutsava.retrieval.search_words`). This loop finds such rows every
minute and asks for a batch at a time. With nothing to do it costs three indexed
reads; with embeddings, not even those.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Protocol

from yuyutsava.retrieval.search_words import WriteWords

logger = logging.getLogger("yuyutsava.daemon.search_words")

_EVERY_SEC = 60.0
_LONGEST_WAIT_SEC = 30 * 60.0

#: Model calls to one source in one round, so a large import cannot use up a
#: provider's limit in one go.
_BATCHES_PER_ROUND = 5


class Wordless(Protocol):
    """A store whose rows may lack search words."""

    async def fill_words(self, write: WriteWords) -> int:
        """Settle one batch; the number of rows settled, 0 when none are left."""
        ...


class SearchWordsLoop:
    """A daemon :class:`~yuyutsava.daemon.loops.Loop` over a few stores."""

    def __init__(self, write: WriteWords | None, stores: Sequence[Wordless]) -> None:
        """*write* is ``None`` when the user switched search words off."""
        self._write = write
        self._stores = tuple(stores)

    async def run(self, stop_event: asyncio.Event) -> None:
        """Fill words until *stop_event* is set, more slowly while the model fails."""
        wait = _EVERY_SEC
        while not await _stopped_within(stop_event, wait if self._write else None):
            try:
                settled = await self.fill_once()
            except Exception as exc:  # noqa: BLE001 — any model or database fault; the next round retries
                wait = min(wait * 2, _LONGEST_WAIT_SEC)
                logger.warning("search words: %s; trying again in %.0f min", exc, wait / 60)
                continue
            wait = _EVERY_SEC
            if settled:
                logger.info("search words: %d saved item(s) are now easier to find", settled)

    async def fill_once(self) -> int:
        """One round over every store. Returns how many rows were settled."""
        if self._write is None:
            return 0
        total = 0
        for store in self._stores:
            for _ in range(_BATCHES_PER_ROUND):
                settled = await store.fill_words(self._write)
                total += settled
                if not settled:
                    break
        return total


async def _stopped_within(stop_event: asyncio.Event, seconds: float | None) -> bool:
    """Whether *stop_event* was set within *seconds* (``None``: wait for it)."""
    try:
        await asyncio.wait_for(stop_event.wait(), seconds)
    except asyncio.TimeoutError:
        return False
    return True


__all__ = ["SearchWordsLoop", "Wordless"]
