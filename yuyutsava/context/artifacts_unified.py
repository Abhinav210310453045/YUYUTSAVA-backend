"""One ``artifacts`` implementation, both backends (ADR-002, ADR-006).

Artifacts are the offload target for oversized tool results, so ``put`` sits on
the hot path of every large tool call. Three properties follow from that:

* **``get`` is windowed.** Callers read a slice, never the whole body, except
  for the internal ``length=-1`` read that ``grep`` uses.
* **Indexing is fire-and-forget.** Cutting a body into passages runs in a
  background task so it cannot add latency to the tool turn, and never raises
  into the caller. What a process did not finish is indexed by the first
  :meth:`UnifiedArtifactStore.recall` that needs it.
* **``recall`` is a declared capability.** ``supports_recall`` says whether it
  is switched on; both backends can do it (:mod:`yuyutsava.retrieval.search`).

``created_ts`` is written by the application on both backends, never by the
database's own clock: ``delete_older_than`` compares it against an
application-side cutoff, so skew between the two hosts would move the retention
boundary by exactly that amount.

Parity verified on both live backends by
``test/storage/test_artifact_store_parity.py``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite

from yuyutsava.context.artifacts import (
    DEFAULT_SLICE_CHARS,
    ArtifactSlice,
    ArtifactStore,
    RecallHit,
    _slice,
    mint_artifact_id,
    mint_chunk_id,
)
from yuyutsava.retrieval.chunking import chunk_text
from yuyutsava.retrieval.search import RowSearch
from yuyutsava.retrieval.table import SearchTable
from yuyutsava.retrieval.text import SqliteTextSearch
from yuyutsava.storage.base import BaseSqliteStore
from yuyutsava.storage.dialect import Dialect, PostgresDialect, SqliteDialect
from yuyutsava.storage.paths import state_db_path

logger = logging.getLogger("yuyutsava.context.artifacts_unified")

_ARTIFACT_CHUNKS_TABLE = SearchTable(
    table="artifact_chunks",
    id_col="chunk_id",
    text_col="text",
    extra_cols=("artifact_id", "char_offset"),
    row_key="row_num",
)

#: Keeps the rows of ``artifacts a`` that have no passages yet.
_UNINDEXED = "AND NOT EXISTS (SELECT 1 FROM artifact_chunks c WHERE c.artifact_id = a.artifact_id)"

#: How long :meth:`UnifiedArtifactStore.recall` waits for bodies still being indexed.
_INDEXING_WAIT_SEC = 5.0


class ArtifactSchema(BaseSqliteStore):
    """SQLite DDL owner: the bodies, and the passages recall searches.

    ``artifact_chunks_gone`` is what ``ON DELETE CASCADE`` is on Postgres: it
    covers the TTL sweep and a session purge alike.
    """

    _SCHEMA_VERSION: ClassVar[int] = 2
    _META_TABLE: ClassVar[str] = "artifacts_meta"
    _SCHEMA_SQL: ClassVar[str] = """
        CREATE TABLE IF NOT EXISTS artifacts_meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS artifacts (
            artifact_id TEXT PRIMARY KEY,
            thread_id   TEXT NOT NULL,
            tool_name   TEXT NOT NULL,
            content     TEXT NOT NULL,
            size_chars  INTEGER NOT NULL,
            created_ts  REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS artifacts_thread_idx  ON artifacts (thread_id);
        CREATE INDEX IF NOT EXISTS artifacts_created_idx ON artifacts (created_ts);
        CREATE TABLE IF NOT EXISTS artifact_chunks (
            row_num      INTEGER PRIMARY KEY,
            chunk_id     TEXT NOT NULL UNIQUE,
            artifact_id  TEXT NOT NULL,
            thread_id    TEXT NOT NULL,
            seq          INTEGER NOT NULL,
            char_offset  INTEGER NOT NULL,
            text         TEXT NOT NULL,
            search_words TEXT NOT NULL DEFAULT '',
            created_ts   REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS artifact_chunks_thread_idx
            ON artifact_chunks (thread_id);
        CREATE INDEX IF NOT EXISTS artifact_chunks_artifact_idx
            ON artifact_chunks (artifact_id);
        CREATE TRIGGER IF NOT EXISTS artifact_chunks_gone AFTER DELETE ON artifacts BEGIN
            DELETE FROM artifact_chunks WHERE artifact_id = old.artifact_id;
        END;
    """

    async def _migrate(self, conn: aiosqlite.Connection) -> None:
        await super()._migrate(conn)
        await SqliteTextSearch(_ARTIFACT_CHUNKS_TABLE).install(conn)


class UnifiedArtifactStore(ArtifactStore):
    """``artifacts`` — offloaded tool results, with recall where available."""

    def __init__(
        self,
        dialect: Dialect,
        *,
        embedder: Any | None = None,
        pool: Any | None = None,
        semantic_recall: bool = False,
        chunk_chars: int = 1_200,
    ) -> None:
        self._d = dialect
        self._recall_enabled = semantic_recall
        self._chunk_chars = chunk_chars
        self._rows = RowSearch(
            dialect,
            _ARTIFACT_CHUNKS_TABLE,
            what="artifacts",
            log=logger,
            embedder=embedder,
            pool=pool,
        )
        self._index_tasks: set[asyncio.Task] = set()

    @property
    def supports_recall(self) -> bool:
        """Whether :meth:`recall` does anything. Callers branch on it."""
        return self._recall_enabled

    async def put(self, thread_id: str, tool_name: str, content: str) -> str:
        d = self._d
        artifact_id = mint_artifact_id()

        async def _do(conn):
            # Postgres carries artifacts_thread_fk; no-op on SQLite.
            await d.ensure_parent(conn, thread_id)
            await conn.execute(
                f"INSERT INTO artifacts "
                f"(artifact_id, thread_id, tool_name, content, size_chars, created_ts) "
                f"VALUES ({d.ph(5)}, {d.ts_param()})",
                (artifact_id, thread_id, tool_name, content, len(content), time.time()),
            )

        await d.write(_do)

        if self._recall_enabled:
            # Fire-and-forget: indexing must never add latency to the tool turn.
            task = asyncio.create_task(self._index_artifact(artifact_id, thread_id, content))
            self._index_tasks.add(task)
            task.add_done_callback(self._index_tasks.discard)
        return artifact_id

    async def _index_artifact(self, artifact_id: str, thread_id: str, content: str) -> None:
        """Cut a body into passages recall can find. Never raises."""
        try:
            chunks = chunk_text(content, target_chars=self._chunk_chars)
            if not chunks:
                return
            vectors = await self._rows.vectors([c.text for c in chunks], of=artifact_id)

            async def _do(conn: Any) -> None:
                # Deleted meanwhile, or indexed by another process: nothing to do.
                cur = await conn.execute(
                    f"SELECT 1 FROM artifacts a WHERE artifact_id = {self._d.ph()} {_UNINDEXED}",
                    (artifact_id,),
                )
                if await cur.fetchone() is None:
                    return
                for chunk, vector in zip(chunks, vectors):
                    row = {
                        "chunk_id": mint_chunk_id(),
                        "artifact_id": artifact_id,
                        "thread_id": thread_id,
                        "seq": chunk.seq,
                        "char_offset": chunk.char_offset,
                        "text": chunk.text,
                    }
                    await self._rows.insert(conn, row, vector)

            await self._d.write(_do)
        except Exception:
            logger.warning("artifacts: indexing %s failed", artifact_id, exc_info=True)

    async def _index_the_rest(self, thread_id: str) -> None:
        """Index this thread's bodies that are not indexed: still being written,
        saved before there was an index, or by a process that ended too soon."""
        if self._index_tasks:
            await asyncio.wait(set(self._index_tasks), timeout=_INDEXING_WAIT_SEC)
        async with self._d.reading() as conn:
            cur = await conn.execute(
                f"SELECT artifact_id, content FROM artifacts a "
                f"WHERE thread_id = {self._d.ph()} {_UNINDEXED}",
                (thread_id,),
            )
            missing = [(r["artifact_id"], r["content"]) for r in await cur.fetchall()]
        for artifact_id, content in missing:
            await self._index_artifact(artifact_id, thread_id, content)

    async def recall(self, thread_id: str, query: str, k: int = 5) -> list[RecallHit]:
        """Top-k passages of this thread's offloaded results for *query*.

        Returns ``[]`` when recall is switched off rather than raising, so a
        caller that skipped the ``supports_recall`` check degrades instead of
        breaking. Hits resolve via
        ``ctx_fetch_artifact(artifact_id, offset=char_offset)``.
        """
        if not self._recall_enabled:
            return []
        await self._index_the_rest(thread_id)
        hits = await self._rows.search(
            query, k, where=f"AND thread_id = {self._d.ph()}", params=[thread_id]
        )
        return [_to_recall_hit(h) for h in hits]

    async def get(
        self, artifact_id: str, offset: int = 0, length: int = DEFAULT_SLICE_CHARS
    ) -> ArtifactSlice | None:
        d = self._d
        async with d.reading() as conn:
            cur = await conn.execute(
                f"SELECT content FROM artifacts WHERE artifact_id = {d.ph()}",
                (artifact_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        body, total = _slice(row["content"], offset, length)
        return ArtifactSlice(
            artifact_id=artifact_id, content=body, offset=offset, total_chars=total
        )

    async def delete_older_than(self, cutoff_ts: float) -> int:
        d = self._d

        async def _do(conn):
            cur = await conn.execute(
                f"DELETE FROM artifacts WHERE created_ts < {d.ts_param()}",
                (cutoff_ts,),
            )
            return cur.rowcount or 0

        return await d.write(_do)


def _to_recall_hit(hit: Any) -> RecallHit:
    snippet = hit.text if len(hit.text) <= 240 else hit.text[:240] + " …"
    return RecallHit(
        artifact_id=hit.payload["artifact_id"],
        char_offset=int(hit.payload["char_offset"]),
        score=float(hit.score),
        snippet=snippet,
    )


def sqlite_artifact_store(
    db_path: Path | None = None, *, semantic_recall: bool = False, chunk_chars: int = 1_200
) -> UnifiedArtifactStore:
    return UnifiedArtifactStore(
        SqliteDialect(ArtifactSchema(db_path or state_db_path())),
        semantic_recall=semantic_recall,
        chunk_chars=chunk_chars,
    )


def pg_artifact_store(
    pool,
    *,
    embedder: Any | None = None,
    semantic_recall: bool = False,
    chunk_chars: int = 1_200,
) -> UnifiedArtifactStore:
    return UnifiedArtifactStore(
        PostgresDialect(pool),
        embedder=embedder,
        pool=pool,
        semantic_recall=semantic_recall,
        chunk_chars=chunk_chars,
    )


__all__ = [
    "ArtifactSchema",
    "UnifiedArtifactStore",
    "pg_artifact_store",
    "sqlite_artifact_store",
]
