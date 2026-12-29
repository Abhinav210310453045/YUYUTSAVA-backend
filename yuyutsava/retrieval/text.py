"""Search by words, for a store with no embeddings.

SQLite uses its built-in full-text index (FTS5): BM25 ranking, English stemming,
nothing to install. Postgres uses its own full-text search. Both read a row's
text together with its :data:`~yuyutsava.retrieval.table.WORDS_COL` — other words
people would use for it, added when it was saved — which is what lets "fitness
centre" find a note about a gym. ``test/retrieval/test_recall_quality.py``
measures how well that works.

The SQLite index is kept in step by triggers, so every writer is covered,
including the bulk deletes in :mod:`yuyutsava.core.purge` that never touch a store.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from typing import Any

from yuyutsava.retrieval.hit import Hit
from yuyutsava.retrieval.table import WORDS_COL, SearchTable
from yuyutsava.retrieval.words import query_words

logger = logging.getLogger("yuyutsava.retrieval.text")

#: Marks (``Mc``, ``Mn``) belong to words: without them Hindi splits into fragments.
TOKENIZER = "porter unicode61 categories 'L* N* Co Mc Mn'"

#: A hit scoring under this share of the best hit is left out. On the recall set
#: it drops half of the unrelated hits and none of the right ones.
WEAKEST_SHARE = 0.3


def _hit(table: SearchTable, row: Any) -> Hit:
    # 0.0, not the rank: `score` means cosine similarity, and a word rank on the
    # same field would let a caller compare the two.
    payload = {c: row[c] for c in table.extra_cols}
    return Hit(id=row[table.id_col], text=row[table.text_col], score=0.0, payload=payload)


class SqliteTextSearch:
    """An FTS5 index over one :class:`SearchTable`, and the search that uses it."""

    def __init__(self, table: SearchTable) -> None:
        self._t = table
        self._fts = f"{table.table}_fts"
        self._ddl = self._statements()

    def _statements(self) -> dict[str, str]:
        """Index object name to the exact SQL that creates it.

        Spelled the way SQLite stores it (no ``IF NOT EXISTS``), because
        :meth:`install` compares the two to see whether an index is current.
        """
        t, fts = self._t, self._fts
        if t.row_key:
            columns = f"{t.text_col}, {WORDS_COL}"
            options = f", content='{t.table}', content_rowid='{t.row_key}'"
            add = (
                f"INSERT INTO {fts}(rowid, {columns}) "
                f"VALUES (new.{t.row_key}, new.{t.text_col}, new.{WORDS_COL});"
            )
            drop = (
                f"INSERT INTO {fts}({fts}, rowid, {columns}) "
                f"VALUES ('delete', old.{t.row_key}, old.{t.text_col}, old.{WORDS_COL});"
            )
        else:
            columns, options = f"row_id UNINDEXED, body, {WORDS_COL}", ""
            add = (
                f"INSERT INTO {fts}(row_id, body, {WORDS_COL}) "
                f"VALUES (new.{t.id_col}, {t.document('new.')}, new.{WORDS_COL});"
            )
            drop = f"DELETE FROM {fts} WHERE row_id = old.{t.id_col};"
        on = f"ON {t.table} BEGIN"
        return {
            fts: f'CREATE VIRTUAL TABLE {fts} USING fts5({columns}{options}, tokenize="{TOKENIZER}")',
            f"{fts}_added": f"CREATE TRIGGER {fts}_added AFTER INSERT {on} {add} END",
            f"{fts}_removed": f"CREATE TRIGGER {fts}_removed AFTER DELETE {on} {drop} END",
            f"{fts}_changed": f"CREATE TRIGGER {fts}_changed AFTER UPDATE {on} {drop} {add} END",
        }

    async def install(self, conn: Any) -> None:
        """Create the index, or rebuild it when its definition changed.

        Call it once the table exists, outside a transaction. Rows already in
        the table are indexed. On an SQLite built without FTS5 the triggers are
        removed, so writes keep working, and :meth:`search` matches plainly.
        """
        triggers = [name for name in self._ddl if name != self._fts]
        if not await _has_fts5(conn):
            logger.warning("this SQLite has no full-text search; %s uses plain matching", self._fts)
            for name in triggers:
                await conn.execute(f"DROP TRIGGER IF EXISTS {name}")
            await conn.commit()
            return
        marks = ", ".join("?" for _ in self._ddl)
        cur = await conn.execute(
            f"SELECT name, sql FROM sqlite_master WHERE name IN ({marks})", tuple(self._ddl)
        )
        if {r[0]: r[1] for r in await cur.fetchall()} == self._ddl:
            return
        await conn.execute("BEGIN IMMEDIATE")
        try:
            for name in triggers:
                await conn.execute(f"DROP TRIGGER IF EXISTS {name}")
            await conn.execute(f"DROP TABLE IF EXISTS {self._fts}")
            for statement in self._ddl.values():
                await conn.execute(statement)
            await conn.execute(self._fill())
        except BaseException:
            await conn.rollback()
            raise
        await conn.commit()

    def _fill(self) -> str:
        t, fts = self._t, self._fts
        if t.row_key:
            return f"INSERT INTO {fts}({fts}) VALUES ('rebuild')"
        return (
            f"INSERT INTO {fts}(row_id, body, {WORDS_COL}) "
            f"SELECT {t.id_col}, {t.document()}, {WORDS_COL} FROM {t.table}"
        )

    async def search(
        self, conn: Any, query: str, k: int, *, where: str = "", params: Sequence[Any] = ()
    ) -> list[Hit]:
        """Top-k rows sharing words with *query*, best first, weak ones left out.

        ``where`` is extra ``AND …`` SQL over the table's own columns.
        """
        words = query_words(query)
        if not words:
            return []
        try:
            rows = await self._ranked(conn, words, k, where, params)
        except sqlite3.OperationalError as exc:
            if "no such" not in str(exc):
                raise
            rows = await self._plain(conn, words, k, where, params)
        if not rows:
            return []
        # Ranks are negative, better further from zero; the plain count is not.
        limit = abs(rows[0]["rank_"]) * WEAKEST_SHARE
        return [_hit(self._t, r) for r in rows if abs(r["rank_"]) >= limit]

    async def _ranked(self, conn, words, k, where, params) -> list[Any]:
        t, fts = self._t, self._fts
        same_row = f"t.{t.row_key} = {fts}.rowid" if t.row_key else f"t.{t.id_col} = {fts}.row_id"
        cur = await conn.execute(
            f"SELECT {t.select_cols('t.')}, bm25({fts}) AS rank_ "
            f"FROM {fts} JOIN {t.table} t ON {same_row} "
            f"WHERE {fts} MATCH ? {where} "
            f"ORDER BY rank_, t.{t.created_col} DESC LIMIT ?",
            (" OR ".join(f'"{w}"' for w in words), *params, k),
        )
        return await cur.fetchall()

    async def _plain(self, conn, words, k, where, params) -> list[Any]:
        """Rank by how many of the words appear, for an SQLite without FTS5."""
        t = self._t
        text = f"LOWER({t.document()} || ' ' || {WORDS_COL})"
        count = " + ".join(f"({text} LIKE ?)" for _ in words)
        cur = await conn.execute(
            f"SELECT {t.select_cols()}, ({count}) AS rank_ FROM {t.table} "
            f"WHERE ({count}) > 0 {where} ORDER BY rank_ DESC, {t.created_col} DESC LIMIT ?",
            (*[f"%{w}%" for w in words * 2], *params, k),
        )
        return await cur.fetchall()


async def _has_fts5(conn: Any) -> bool:
    try:
        await conn.execute("SELECT fts5_source_id()")
    except sqlite3.OperationalError:
        return False
    return True


class PostgresTextSearch:
    """Postgres full-text search over one :class:`SearchTable`."""

    def __init__(self, table: SearchTable) -> None:
        self._t = table

    async def search(
        self, conn: Any, query: str, k: int, *, where: str = "", params: Sequence[Any] = ()
    ) -> list[Hit]:
        """Top-k rows sharing words with *query*, best first. *conn* gives mappings."""
        words = query_words(query)
        if not words:
            return []
        t = self._t
        # Spelled exactly as the index in storage/pg/migrations.py, or it is not used.
        document = f"to_tsvector('english', {t.document()} || ' ' || {WORDS_COL})"
        cur = await conn.execute(
            f"SELECT {t.select_cols()} FROM {t.table}, to_tsquery('english', %s) wanted "
            f"WHERE {document} @@ wanted {where} "
            f"ORDER BY ts_rank({document}, wanted) DESC, {t.created_col} DESC LIMIT %s",
            [" | ".join(f"'{w}'" for w in words), *params, k],
        )
        return [_hit(t, r) for r in await cur.fetchall()]


__all__ = ["TOKENIZER", "WEAKEST_SHARE", "PostgresTextSearch", "SqliteTextSearch"]
