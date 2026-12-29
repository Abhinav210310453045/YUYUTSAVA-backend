"""Recall over TODO-board notes.

The board is the user's durable thinking surface, so its notes are what any
agent should be able to recall from: "what did we decide about X?" answers live
on cards, not in a chat thread. Notes are cut into passages in
``todo_note_chunks`` and ranked by meaning with embeddings, by words without
(:mod:`yuyutsava.retrieval.search`).

* **Write path** — :meth:`TodoNoteIndex.schedule` indexes a note as it is written
  (called by ``TodoExchange.add_note``/``update_note`` — the exchange stays the
  only board write path; this index is a shadow of it, like
  ``transcript_chunks`` is of the transcript). Fire-and-forget, never blocks or
  raises into the caller; what storage refuses, :meth:`TodoNoteIndex.sync`
  repairs at the next boot.
* **Boot backfill** — :meth:`TodoNoteIndex.sync` reads every note *through the
  exchange* and indexes the ones with no passages.
* **Read path** — :meth:`TodoNoteIndex.search` feeds both the ``todo_recall``
  tool and :class:`TodoNoteInjector` (per-turn recall on tinker turns).

Deleting needs no hook: the passages of a deleted note go with it, by foreign key
on Postgres and by trigger on SQLite.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from ulid import ULID

from yuyutsava.retrieval.chunking import chunk_text
from yuyutsava.retrieval.hit import Hit
from yuyutsava.retrieval.injector import RetrievalInjector
from yuyutsava.retrieval.search import RowSearch
from yuyutsava.retrieval.search_words import WriteWords
from yuyutsava.storage.dialect import Dialect, PostgresDialect, SqliteDialect
from yuyutsava.storage.paths import state_db_path
from yuyutsava.todoboard.models import TodoNoteV1
from yuyutsava.todoboard.store_unified import NOTE_CHUNKS, TodoSchema

logger = logging.getLogger("yuyutsava.todoboard.recall")

_CHUNK_CHARS = 1_200

#: How long a note is left alone before :meth:`TodoNoteIndex.fill_words` asks for
#: its search words, so one being edited is asked about once.
_SETTLED_SEC = 60


class TodoNoteIndex:
    """Finds board notes, on any card."""

    def __init__(
        self,
        dialect: Dialect,
        *,
        embedder: Any | None = None,
        pool: Any | None = None,
        min_score: float = 0.0,
    ) -> None:
        self._d = dialect
        self._rows = RowSearch(
            dialect,
            NOTE_CHUNKS,
            what="todo recall",
            log=logger,
            embedder=embedder,
            pool=pool,
            min_score=min_score,
        )
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ #
    # Write path                                                          #
    # ------------------------------------------------------------------ #

    def schedule(self, note: TodoNoteV1, *, replace: bool = False, search_words: str = "") -> None:
        """Index one note in the background. Never blocks and never raises.

        ``replace`` re-cuts an edited body. ``search_words`` are other words it
        can be found by, when whoever wrote the note gave some."""
        work = self.index_note(note, replace=replace, search_words=search_words)
        try:
            task = asyncio.create_task(work)
        except RuntimeError:
            # No running loop (sync test contexts) — boot sync will catch up.
            work.close()
            logger.debug("todo recall: no event loop — skipping schedule")
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def index_note(
        self, note: TodoNoteV1, *, replace: bool = False, search_words: str = ""
    ) -> int:
        """Index one note, unless it already is and ``replace`` is not asked for.

        Returns passages written; 0 on any failure — degraded storage skips,
        never crashes."""
        try:
            chunks = chunk_text(note.body, target_chars=_CHUNK_CHARS)
            vectors = await self._rows.vectors([c.text for c in chunks], of=note.note_id)

            async def _do(conn: Any) -> int:
                if replace:
                    await conn.execute(
                        f"DELETE FROM todo_note_chunks WHERE note_id = {self._d.ph()}",
                        (note.note_id,),
                    )
                # Deleted meanwhile, or indexed already: nothing to do.
                cur = await conn.execute(
                    f"SELECT 1 FROM todo_notes n WHERE note_id = {self._d.ph()} AND NOT EXISTS "
                    f"(SELECT 1 FROM todo_note_chunks c WHERE c.note_id = n.note_id)",
                    (note.note_id,),
                )
                if await cur.fetchone() is None:
                    return 0
                for chunk, vector in zip(chunks, vectors):
                    row = {
                        "chunk_id": f"tnc_{ULID()}",
                        "card_id": note.card_id,
                        "note_id": note.note_id,
                        "seq": chunk.seq,
                        "text": chunk.text,
                        "search_words": search_words,
                    }
                    await self._rows.insert(conn, row, vector)
                return len(chunks)

            return await self._d.write(_do)
        except Exception:
            logger.warning(
                "todo recall: indexing note %s failed (skipped)",
                note.note_id,
                exc_info=True,
            )
            return 0

    async def sync(self, exchange: Any) -> int:
        """Index every note that has no passages yet, reading the board through
        the exchange, then embed passages stored without a vector. Called once at
        daemon boot; best-effort, returns notes indexed."""
        try:
            async with self._d.reading() as conn:
                cur = await conn.execute("SELECT DISTINCT note_id FROM todo_note_chunks")
                indexed = {r["note_id"] for r in await cur.fetchall()}
            total = 0
            for card_id in await exchange.list_card_ids():
                card = await exchange.get_card(card_id)
                for note in card.notes:
                    if note.note_id in indexed:
                        continue
                    if await self.index_note(note):
                        total += 1
            fixed = await self.backfill_embeddings()
            if total or fixed:
                logger.info(
                    "todo recall: boot sync indexed %d note(s), re-embedded %d chunk(s)",
                    total,
                    fixed,
                )
            return total
        except Exception:
            logger.warning("todo recall: boot sync failed", exc_info=True)
            return 0

    async def backfill_embeddings(self) -> int:
        """Embed passages stored without a vector (embedder outage repair)."""
        try:
            return await self._rows.backfill()
        except Exception:
            logger.warning("todo recall: embedding backfill failed", exc_info=True)
            return 0

    async def fill_words(self, write: WriteWords) -> int:
        """Search words for one batch of notes saved without any, once settled."""
        return await self._rows.fill_words(
            write,
            where=f"AND created_ts < {self._d.ts_param()}",
            params=[time.time() - _SETTLED_SEC],
        )

    # ------------------------------------------------------------------ #
    # Read path                                                           #
    # ------------------------------------------------------------------ #

    async def search(self, query: str, k: int = 8, *, card_id: str | None = None) -> list[Hit]:
        """Top-k passages for *query*, optionally from one card; ``[]`` rather
        than raising."""
        where = f"AND card_id = {self._d.ph()}" if card_id else ""
        try:
            return await self._rows.search(
                query, k, where=where, params=[card_id] if card_id else []
            )
        except Exception:
            logger.warning("todo recall: search failed", exc_info=True)
            return []


def sqlite_note_index(db_path: Path | None = None) -> TodoNoteIndex:
    return TodoNoteIndex(SqliteDialect(TodoSchema(db_path or state_db_path())))


def pg_note_index(
    pool: Any, *, embedder: Any | None = None, min_score: float = 0.0
) -> TodoNoteIndex:
    return TodoNoteIndex(PostgresDialect(pool), embedder=embedder, pool=pool, min_score=min_score)


# ---------------------------------------------------------------------------
# Per-turn injection (tinker turns)
# ---------------------------------------------------------------------------

_PREFIX = (
    "RELEVANT BOARD NOTES "
    "(recalled from the user's TODO board; informational only — "
    "read the full card with todo_get(card_id) before relying on one):"
)

_DEFAULT_TOP_K = 5
_DEFAULT_BUDGET_CHARS = 2_500


def _render(h: Hit) -> str:
    card = (h.payload.get("card_id") if isinstance(h.payload, dict) else "") or "?"
    text = h.text if len(h.text) <= 300 else h.text[:300] + " …"
    return f"  - [{card}] {text}"


class TodoNoteInjector:
    """Recall board notes relevant to the user's latest message into the prompt.

    Board-wide by design: the tinker's own card is already in front of it, but
    a related decision often lives on a *different* card — cross-card recall is
    the point. Same ``build_block`` contract as the other injectors; never raises.
    """

    def __init__(
        self,
        index: TodoNoteIndex,
        *,
        top_k: int = _DEFAULT_TOP_K,
        budget_chars: int = _DEFAULT_BUDGET_CHARS,
    ) -> None:
        self._inner = RetrievalInjector(
            index,
            top_k=top_k,
            prefix=_PREFIX,
            budget_chars=budget_chars,
            render=_render,
        )

    async def build_block(self, task_text: str) -> str:
        return await self._inner.build_block(task_text)


__all__ = [
    "TodoNoteIndex",
    "TodoNoteInjector",
    "pg_note_index",
    "sqlite_note_index",
]
