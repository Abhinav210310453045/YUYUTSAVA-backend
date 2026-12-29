"""Recall over one conversation's own turns.

The agent's working memory is the LangGraph checkpoint, which the
:class:`~yuyutsava.storage.sweeper.UnifiedSweeper` deletes an hour after a
thread's last write, and compaction replaces old turns with a summary before
that. The verbatim transcript outlives both, so a resumed or long session
*displays* history the agent no longer has. This index closes that gap: every
human and assistant turn is cut into passages in ``transcript_chunks``, and
:class:`~yuyutsava.context.conversation_injector.ConversationInjector` puts the
ones relevant to the user's latest message back in front of the agent.

Two entry points write it, both idempotent by ``source_id``:

* :meth:`TranscriptIndex.index_messages` — each new turn as it is recorded, by
  :class:`~yuyutsava.context.transcript_policy.TranscriptRecorderPolicy`.
* :meth:`TranscriptIndex.backfill_thread` — a thread's durable history, the
  first time the thread is touched.

Turns are ranked by meaning with embeddings and by words without
(:mod:`yuyutsava.retrieval.search`). For the latter a turn needs search words,
which are asked for once it has left the model's view: when compaction evicts it
(:meth:`TranscriptIndex.left_view`), or when it is older than a checkpoint lives
(:meth:`TranscriptIndex.fill_words`).

Everything here is best effort and never raises into a turn.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import time
from collections.abc import Collection, Coroutine, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from ulid import ULID

from yuyutsava.context.transcript_store import TranscriptStore
from yuyutsava.context.transcript_store_unified import TRANSCRIPT_CHUNKS, TranscriptSchema
from yuyutsava.retrieval.chunking import chunk_text
from yuyutsava.retrieval.hit import Hit
from yuyutsava.retrieval.search import RowSearch
from yuyutsava.retrieval.search_words import WriteWords
from yuyutsava.retrieval.store import VectorStore
from yuyutsava.storage.dialect import Dialect, PostgresDialect, SqliteDialect
from yuyutsava.storage.paths import state_db_path
from yuyutsava.storage.voice_store import VoiceMessageStore
from yuyutsava.text import flatten_content

logger = logging.getLogger("yuyutsava.context.transcript_index")

_CHUNK_CHARS = 1_200

#: How long a turn is left alone before :meth:`TranscriptIndex.fill_words` asks
#: for its search words. Until then its chat is probably open and the model can
#: still see it. Matches ``SweeperConfig.checkpoint_ttl_sec``.
_IN_VIEW_SEC = 3_600

_ROLES = {"human": "user", "ai": "assistant"}

#: ``additional_kwargs["lc_source"]`` of the message a compaction leaves behind.
_SUMMARY = "summarization"


class _Said(NamedTuple):
    """One turn to index."""

    source_id: str
    role: str
    text: str


class TranscriptIndex(VectorStore):
    """Finds a thread's earlier turns, and keeps them findable."""

    def __init__(
        self,
        dialect: Dialect,
        *,
        transcripts: TranscriptStore,
        voice: VoiceMessageStore,
        embedder: Any | None = None,
        pool: Any | None = None,
        words: WriteWords | None = None,
    ) -> None:
        """*transcripts* and *voice* hold the durable history a backfill reads.

        *words* writes search words for turns compaction evicts; without it they
        are found by their own words only.
        """
        self._d = dialect
        self._transcripts = transcripts
        self._voice = voice
        self._words = words
        self._rows = RowSearch(
            dialect,
            TRANSCRIPT_CHUNKS,
            what="transcript_index",
            log=logger,
            embedder=embedder,
            pool=pool,
        )
        self._tasks: set[asyncio.Task] = set()
        # Threads already backfilled this process — one durable read per thread.
        self._backfilled: set[str] = set()
        # One writer per thread: a new turn and a backfill hold the same message.
        self._locks: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------------ #
    # Write path                                                          #
    # ------------------------------------------------------------------ #

    def index_messages(self, thread_id: str, messages: Sequence[Any]) -> None:
        """Index new human and assistant turns in the background. Never blocks."""
        turns = [t for m in messages if (t := _from_message(m)) is not None]
        if thread_id and turns:
            self._spawn(self._index(thread_id, turns))

    def left_view(self, thread_id: str, still_in_view: Collection[str]) -> None:
        """The model now sees only *still_in_view* (message ids) of this thread.

        Everything else gets search words in the background, including turns an
        earlier attempt did not finish.
        """
        if self._words is None or self._rows.by_meaning or not thread_id:
            return
        self._spawn(self._words_outside(self._words, thread_id, still_in_view))

    async def ensure_backfilled(self, thread_id: str) -> None:
        """Index a thread's durable history once per process. Never raises.

        Awaited by the injector, so the first turn after a resume already recalls.
        """
        if thread_id and thread_id not in self._backfilled:
            await self.backfill_thread(thread_id)
            self._backfilled.add(thread_id)

    async def backfill_thread(self, thread_id: str) -> int:
        """Index a thread's recorded turns. Returns how many were new."""
        try:
            return await self._index(thread_id, await self._durable_history(thread_id))
        except Exception:
            logger.warning("transcript_index: backfill of %s failed", thread_id, exc_info=True)
            return 0

    async def fill_words(self, write: WriteWords) -> int:
        """Search words for one batch of turns no open chat still shows its model."""
        return await self._rows.fill_words(
            write,
            where=f"AND created_ts < {self._d.ts_param()}",
            params=[time.time() - _IN_VIEW_SEC],
        )

    async def drain(self, timeout: float = 5.0) -> None:
        """Let background writes finish (up to *timeout*), cancel the rest.

        Called before the pool closes: a write still running at teardown would
        otherwise reach a closed pool and fail noisily (R-BUG-13). What is
        dropped is picked up by the next backfill or the next eviction.
        """
        pending = {t for t in self._tasks if not t.done()}
        if not pending:
            return
        _done, late = await asyncio.wait(pending, timeout=timeout)
        for task in late:
            task.cancel()
        if late:
            await asyncio.gather(*late, return_exceptions=True)
            logger.info(
                "transcript_index: dropped %d unfinished index write(s) at close", len(late)
            )

    def _spawn(self, work: Coroutine[Any, Any, Any]) -> None:
        # An empty context: these start inside a graph run, whose callbacks would
        # otherwise stream a background model call into the user's chat.
        task = asyncio.create_task(work, context=contextvars.Context())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _durable_history(self, thread_id: str) -> list[_Said]:
        """Every turn on record for the thread, typed and spoken."""
        turns: list[_Said] = []
        after = 0
        while page := await self._transcripts.list_messages(thread_id, after_seq=after):
            after = page[-1].seq
            for m in page:
                data = m.content.get("data", {})
                turn = _said(m.message_id, m.type, data.get("content", ""), data)
                if turn is not None:
                    turns.append(turn)
        # A spoken turn is recorded in both places; one passage is enough.
        typed = {t.text for t in turns}
        after = 0
        while page := await self._voice.list_messages(thread_id, after_seq=after):
            after = page[-1].seq
            for m in page:
                text = m.text.strip()
                if text and text not in typed:
                    turns.append(_Said(f"{thread_id}:{m.seq}", m.role, text))
        return turns

    async def _index(self, thread_id: str, turns: Sequence[_Said]) -> int:
        """Store passages for the turns not indexed yet. Never raises."""
        async with self._locks.setdefault(thread_id, asyncio.Lock()):
            try:
                return await self._index_new(thread_id, turns)
            except Exception:
                logger.warning("transcript_index: indexing %s failed", thread_id, exc_info=True)
                return 0

    async def _index_new(self, thread_id: str, turns: Sequence[_Said]) -> int:
        known = await self._indexed(thread_id)
        new = [t for t in turns if t.source_id not in known]
        passages = [
            (t, chunk) for t in new for chunk in chunk_text(t.text, target_chars=_CHUNK_CHARS)
        ]
        if not passages:
            return 0
        vectors = await self._rows.vectors([c.text for _, c in passages], of=thread_id)

        async def _do(conn: Any) -> None:
            await self._d.ensure_parent(conn, thread_id)
            for (turn, chunk), vector in zip(passages, vectors):
                row = {
                    "chunk_id": f"tch_{ULID()}",
                    "thread_id": thread_id,
                    "source_id": turn.source_id,
                    "role": turn.role,
                    "seq": chunk.seq,
                    "text": chunk.text,
                }
                await self._rows.insert(conn, row, vector)

        await self._d.write(_do)
        return len(new)

    async def _indexed(self, thread_id: str) -> set[str]:
        async with self._d.reading() as conn:
            cur = await conn.execute(
                f"SELECT DISTINCT source_id FROM transcript_chunks WHERE thread_id = {self._d.ph()}",
                (thread_id,),
            )
            return {r["source_id"] for r in await cur.fetchall()}

    async def _words_outside(
        self, write: WriteWords, thread_id: str, in_view: Collection[str]
    ) -> None:
        where, params = self._scope(thread_id, in_view)
        try:
            while await self._rows.fill_words(write, where=where, params=params):
                pass
        except Exception as exc:  # noqa: BLE001 — any model or database fault; recall still works
            logger.warning(
                "transcript_index: no search words for %s (%s); older turns are found by "
                "their own words",
                thread_id,
                exc,
            )

    # ------------------------------------------------------------------ #
    # Read path                                                           #
    # ------------------------------------------------------------------ #

    async def search(
        self, query: str, k: int = 5, filters: Mapping[str, Any] | None = None
    ) -> list[Hit]:
        """Top-k passages for *query*; ``[]`` rather than raising.

        ``filters["thread_id"]`` limits it to one conversation, and
        ``filters["in_view"]`` leaves out the turns with these message ids.
        """
        wanted = filters or {}
        where, params = self._scope(wanted.get("thread_id"), wanted.get("in_view") or ())
        try:
            return await self._rows.search(query, k, where=where, params=params)
        except Exception:
            logger.warning("transcript_index: search failed", exc_info=True)
            return []

    def _scope(self, thread_id: str | None, in_view: Collection[str]) -> tuple[str, list[Any]]:
        """``AND …`` for one thread's turns, without those in view."""
        where, params = "", []
        if thread_id:
            where, params = f"AND thread_id = {self._d.ph()}", [thread_id]
        if in_view:
            where += f" AND source_id NOT IN ({self._d.ph(len(in_view))})"
            params += in_view
        return where, params


def _said(
    source_id: str | None, kind: str, content: Any, extras: Mapping[str, Any]
) -> _Said | None:
    """A turn worth indexing, or ``None``: no prose, not said by either side, or
    a compaction's summary, which is about the turns and not one of them."""
    role = _ROLES.get(kind)
    if role is None or not source_id:
        return None
    if (extras.get("additional_kwargs") or {}).get("lc_source") == _SUMMARY:
        return None
    text = flatten_content(content).strip()
    return _Said(str(source_id), role, text) if text else None


def _from_message(message: Any) -> _Said | None:
    return _said(
        getattr(message, "id", None),
        getattr(message, "type", ""),
        getattr(message, "content", ""),
        {"additional_kwargs": getattr(message, "additional_kwargs", None)},
    )


def sqlite_transcript_index(db_path: Path | None = None, **parts: Any) -> TranscriptIndex:
    """The index in ``state.db``. *parts* as in :class:`TranscriptIndex`."""
    return TranscriptIndex(SqliteDialect(TranscriptSchema(db_path or state_db_path())), **parts)


def pg_transcript_index(pool: Any, **parts: Any) -> TranscriptIndex:
    """The index in Postgres. *parts* as in :class:`TranscriptIndex`."""
    return TranscriptIndex(PostgresDialect(pool), pool=pool, **parts)


__all__ = ["TranscriptIndex", "pg_transcript_index", "sqlite_transcript_index"]
