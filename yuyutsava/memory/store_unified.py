"""One ``memories`` implementation, both backends (ADR-002, ADR-006).

One store over :mod:`yuyutsava.storage.dialect`. Finding a memory is
:class:`~yuyutsava.retrieval.search.RowSearch`'s job: by meaning on Postgres
with an embedder, by words everywhere else.

``created_ts`` is written by the application on both backends, never by the
database's own clock: it is the tiebreaker between equally good matches.

**No memory is dropped for looking like another one.** Two texts that share most
of their words are as likely to be a fact and its update ("the dog is called
Rex", then "Max") as the same fact twice, and neither word overlap nor cosine
similarity can tell which: on ``test/retrieval/data/similar_facts.json`` a cosine
threshold of 0.97 throws away 42 of 60 updates. So :meth:`UnifiedMemoryStore.similar`
finds them and ``mem_save`` lets the agent decide. Only identical text is skipped
silently, and near-copies of the kinds code writes on its own.

Parity is verified on both live backends by
``test/storage/test_memory_store_parity.py``.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite

from yuyutsava.memory.store import (
    TOLD_KINDS,
    VALID_KINDS,
    MemoryHit,
    MemoryStore,
    mint_memory_id,
)
from yuyutsava.retrieval.pg import by_name_or_position
from yuyutsava.retrieval.search import RowSearch
from yuyutsava.retrieval.search_words import WriteWords
from yuyutsava.retrieval.table import SearchTable
from yuyutsava.retrieval.text import SqliteTextSearch
from yuyutsava.retrieval.words import overlap
from yuyutsava.storage.base import BaseSqliteStore, add_missing_column
from yuyutsava.storage.dialect import Dialect, PostgresDialect, SqliteDialect
from yuyutsava.storage.paths import state_db_path

logger = logging.getLogger("yuyutsava.memory.store_unified")

_MEMORIES_TABLE = SearchTable(
    table="memories",
    id_col="memory_id",
    text_col="text",
    extra_cols=("kind",),
)

#: Two memories sharing this much are worth asking the agent about. On the set
#: above it catches 55 of 60 reworded copies and every update, and none of the
#: 3,540 pairs of unrelated facts.
SIMILAR_OVERLAP = 0.3
_SIMILAR_CANDIDATES = 10


class MemorySchema(BaseSqliteStore):
    """SQLite DDL owner, word index included."""

    _SCHEMA_VERSION: ClassVar[int] = 2
    _META_TABLE: ClassVar[str] = "memories_meta"
    _SCHEMA_SQL: ClassVar[str] = """
        CREATE TABLE IF NOT EXISTS memories_meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memories (
            memory_id        TEXT PRIMARY KEY,
            kind             TEXT NOT NULL,
            text             TEXT NOT NULL,
            source_thread_id TEXT,
            metadata         TEXT NOT NULL DEFAULT '{}',
            created_ts       REAL NOT NULL,
            search_words     TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS memories_kind_idx ON memories (kind);
    """

    async def _migrate(self, conn: aiosqlite.Connection) -> None:
        # v1 -> v2: other words a memory can be found by.
        await add_missing_column(conn, "memories", "search_words", "TEXT NOT NULL DEFAULT ''")
        await super()._migrate(conn)
        await SqliteTextSearch(_MEMORIES_TABLE).install(conn)


def _kind_filter(kinds: tuple[str, ...] | None, d: Dialect) -> tuple[str, list]:
    """``AND kind IN (...)`` — the portable form.

    Postgres used ``kind = ANY(%s)`` with a list parameter and SQLite an
    expanded ``IN``; the two are not interchangeable, and this clause decides
    which memories survive a session purge, so it is worth having exactly one.
    """
    if not kinds:
        return "", []
    return f"AND kind IN ({d.ph(len(kinds))})", list(kinds)


class UnifiedMemoryStore(MemoryStore):
    """``memories`` — recall by meaning where the backend supports it, else by words."""

    def __init__(
        self,
        dialect: Dialect,
        *,
        embedder: Any | None = None,
        pool: Any | None = None,
        min_score: float = 0.0,
        dedup_threshold: float = 1.1,
    ) -> None:
        self._d = dialect
        # > 1.0 disables dedup (the default when constructed bare, e.g. in tests).
        self._dedup_threshold = dedup_threshold
        self._rows = RowSearch(
            dialect,
            _MEMORIES_TABLE,
            what="memory",
            log=logger,
            embedder=embedder,
            pool=pool,
            min_score=min_score,
        )

    async def fill_words(self, write: WriteWords) -> int:
        """Search words for one batch of memories saved without any."""
        return await self._rows.fill_words(write)

    @property
    def supports_semantic_search(self) -> bool:
        """Whether recall ranks by meaning rather than word overlap."""
        return self._rows.by_meaning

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
        if kind not in VALID_KINDS:
            # Coerced, not rejected: a bad kind must never cost the user a memory.
            kind = "fact"
        d = self._d
        memory_id = mint_memory_id()
        now = time.time()

        # Without a vector the row is degraded, not broken: still found by words,
        # and backfill_embeddings repairs it.
        (embedding,) = await self._rows.vectors([text], of=memory_id)

        cols = ["memory_id", "kind", "text"]
        vals = [f"{d.ph(3)}"]
        params: list[Any] = [memory_id, kind, text]
        if d.supports_vectors:
            cols.append("embedding")
            vals.append(f"{d.ph()}::vector")
            params.append(embedding)
        cols += ["search_words", "source_thread_id", "metadata", "created_ts"]
        vals.append(f"{d.ph(2)}, {d.json_param()}, {d.ts_param()}")
        params += [search_words, source_thread_id, json.dumps(metadata or {}), now]

        async def _do(conn):
            # Dedup probe, parent upsert and insert commit together, so a crash
            # cannot leave a thread row without its memory or vice versa.
            if replaces:
                await conn.execute(f"DELETE FROM memories WHERE memory_id = {d.ph()}", (replaces,))
            same = await self._already_there(conn, kind, text, embedding)
            if same is not None:
                logger.debug("memory: already kept as %s (kind=%s), skipping insert", same, kind)
                return same
            # source_thread_id FKs to threads (ON DELETE SET NULL) on Postgres;
            # no-op on a falsy id and on SQLite entirely.
            await d.ensure_parent(conn, source_thread_id)
            await conn.execute(
                f"INSERT INTO memories ({', '.join(cols)}) VALUES ({', '.join(vals)})",
                params,
            )
            return memory_id

        return await d.write(_do)

    async def _already_there(
        self, conn: Any, kind: str, text: str, embedding: str | None
    ) -> str | None:
        """The id of a memory that makes storing this one pointless."""
        if self._dedup_threshold > 1.0:
            return None
        d = self._d
        # Identical text needs no embedder, so it holds on SQLite, with the
        # embedder down, and against a copy stored without a vector.
        cur = await conn.execute(
            f"SELECT memory_id FROM memories WHERE kind = {d.ph()} AND text = {d.ph()} LIMIT 1",
            [kind, text],
        )
        row = await cur.fetchone()
        if row is not None:
            return by_name_or_position(row, ("memory_id",))[0]
        if kind in TOLD_KINDS:
            return None
        where, params = _kind_filter((kind,), d)
        return await self._rows.nearest(
            conn, embedding, self._dedup_threshold, where=where, params=params
        )

    async def similar(self, text: str, kind: str, limit: int = 3) -> list[MemoryHit]:
        """Memories about the same thing as *text*: a copy of it, or what it updates."""
        if self._dedup_threshold > 1.0:
            return []
        kinds = TOLD_KINDS if kind in TOLD_KINDS else (kind,)
        hits = await self.search(text, _SIMILAR_CANDIDATES, kinds)
        close = [
            h
            for h in hits
            if h.score >= self._dedup_threshold or overlap(text, h.text) >= SIMILAR_OVERLAP
        ]
        return close[:limit]

    async def search(
        self, query: str, k: int = 5, kinds: tuple[str, ...] | None = None
    ) -> list[MemoryHit]:
        """Top-k memories for *query*, best first.

        The ``kinds`` filter holds however the ranking is done, so a store
        without embeddings never returns a kind the caller excluded.
        """
        where, params = _kind_filter(kinds, self._d)
        return [
            MemoryHit(memory_id=h.id, kind=h.payload["kind"], text=h.text, score=h.score)
            for h in await self._rows.search(query, k, where=where, params=params)
        ]

    async def backfill_embeddings(self, *, batch_size: int = 64, max_rows: int = 2000) -> int:
        """Embed rows stored without a vector. Returns rows repaired.

        **Always present.** On a backend without vectors there is nothing to
        repair, so 0 is the true answer — and that is what lets the three
        ``getattr(store, "backfill_embeddings", None)`` call sites simply call.
        """
        return await self._rows.backfill(batch_size=batch_size, max_rows=max_rows)


def sqlite_memory_store(
    db_path: Path | None = None, *, dedup_threshold: float = 1.1
) -> UnifiedMemoryStore:
    """The keyword store; with ``dedup_threshold`` at most 1.0, identical text
    of the same kind is stored once (there are no vectors for near-duplicates)."""
    return UnifiedMemoryStore(
        SqliteDialect(MemorySchema(db_path or state_db_path())), dedup_threshold=dedup_threshold
    )


def pg_memory_store(
    pool, embedder, *, min_score: float = 0.0, dedup_threshold: float = 1.1
) -> UnifiedMemoryStore:
    return UnifiedMemoryStore(
        PostgresDialect(pool),
        embedder=embedder,
        pool=pool,
        min_score=min_score,
        dedup_threshold=dedup_threshold,
    )


__all__ = [
    "MemorySchema",
    "UnifiedMemoryStore",
    "pg_memory_store",
    "sqlite_memory_store",
]
