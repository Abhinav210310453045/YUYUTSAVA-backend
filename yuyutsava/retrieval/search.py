"""The one search every recall store uses, whatever its database can do.

With Postgres and an embedder, rows are ranked by meaning. Without either, they
are ranked by words (:mod:`yuyutsava.retrieval.text`), and so is a single query
whose embedding failed. A store describes its table once and never asks which.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from yuyutsava.retrieval.hit import Hit
from yuyutsava.retrieval.pg import PgVectorSearch
from yuyutsava.retrieval.query import document_vectors, query_vector
from yuyutsava.retrieval.table import SearchTable
from yuyutsava.retrieval.text import PostgresTextSearch, SqliteTextSearch
from yuyutsava.storage.dialect import Dialect


class RowSearch:
    """Finds rows of one table, and writes them so they can be found."""

    def __init__(
        self,
        dialect: Dialect,
        table: SearchTable,
        *,
        what: str,
        log: logging.Logger,
        embedder: Any | None = None,
        pool: Any | None = None,
        min_score: float = 0.0,
    ) -> None:
        """*what* names the store in *log* lines. *embedder* and *pool* are used
        only where the database stores vectors; elsewhere they are ignored."""
        self._d = dialect
        self._t = table
        self._what = what
        self._log = log
        self._pool = pool
        self._embedder = embedder if dialect.supports_vectors and pool is not None else None
        self._vectors = (
            PgVectorSearch(pool, table, min_score=min_score) if self._embedder is not None else None
        )
        self._words = (
            PostgresTextSearch(table) if dialect.supports_vectors else SqliteTextSearch(table)
        )

    @property
    def by_meaning(self) -> bool:
        """Whether rows are ranked by meaning rather than by the words they share."""
        return self._vectors is not None

    async def search(
        self, query: str, k: int, *, where: str = "", params: Sequence[Any] = ()
    ) -> list[Hit]:
        """Top-k rows for *query*. ``where`` is extra ``AND …`` SQL in this dialect."""
        if self._vectors is not None:
            qvec = await query_vector(self._embedder, query, what=self._what, log=self._log)
            if qvec is not None:
                # The pool's own connection: the vector engine reads rows by
                # position, and the dialect's connection gives mappings.
                async with self._pool.connection() as conn:
                    return await self._vectors.vector_search(
                        conn, qvec, k, where=where, params=list(params)
                    )
        async with self._d.reading() as conn:
            return await self._words.search(conn, query, k, where=where, params=params)

    async def vectors(self, texts: list[str], *, of: str) -> list[str | None]:
        """One vector per text to store with it; ``None`` for each without an embedder."""
        if self._embedder is None:
            return [None] * len(texts)
        return await document_vectors(
            self._embedder, texts, what=f"{self._what} {of}", log=self._log
        )

    async def insert(self, conn: Any, row: Mapping[str, Any], vector: str | None) -> None:
        """Insert *row* (column to plain value) with its *vector*, on *conn*."""
        d = self._d
        columns, marks, values = list(row), [d.ph()] * len(row), list(row.values())
        if d.supports_vectors:
            columns.append(self._t.embedding_col)
            marks.append(f"{d.ph()}::vector")
            values.append(vector)
        await conn.execute(
            f"INSERT INTO {self._t.table} ({', '.join(columns)}) VALUES ({', '.join(marks)})",
            values,
        )

    async def nearest(
        self, conn: Any, vector: str | None, threshold: float, *, where: str, params: list[Any]
    ) -> str | None:
        """The id of a row whose vector is within *threshold*; ``None`` without vectors."""
        if self._vectors is None or vector is None:
            return None
        return await self._vectors.find_duplicate(
            conn, vector, threshold, where=where, params=params
        )

    async def backfill(self, *, batch_size: int = 64, max_rows: int = 2000) -> int:
        """Embed rows stored without a vector; 0 where there are no vectors."""
        if self._vectors is None:
            return 0
        return await self._vectors.backfill(
            self._embedder, batch_size=batch_size, max_rows=max_rows
        )


__all__ = ["RowSearch"]
