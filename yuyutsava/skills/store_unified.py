"""One ``skills`` implementation, both backends (ADR-002, ADR-006).

The ``SKILL.md`` files are the source of truth; this is the index that finds the
ones a task needs. Finding is :class:`~yuyutsava.retrieval.search.RowSearch`'s
job: by meaning on Postgres with an embedder, by words everywhere else. Which of
the two it is, is a declared capability (``supports_semantic_search``), and
``backfill_embeddings`` exists on every backend, so no caller probes for either.

Parity is verified on both live backends by
``test/storage/test_skill_store_parity.py``.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import aiosqlite

from yuyutsava.retrieval.hit import Hit
from yuyutsava.retrieval.search import RowSearch
from yuyutsava.retrieval.table import SearchTable
from yuyutsava.retrieval.text import SqliteTextSearch
from yuyutsava.skills.store import SkillStore
from yuyutsava.storage.base import BaseSqliteStore, add_missing_column
from yuyutsava.storage.dialect import Dialect, PostgresDialect, SqliteDialect
from yuyutsava.storage.paths import state_db_path

if TYPE_CHECKING:  # `skills.registry` pulls in the agent stack, which imports
    # back into skills — a cycle that only bites when this module is imported
    # first. SkillMeta is used purely as an annotation, so deferring it is free.
    from yuyutsava.skills.registry import SkillMeta

logger = logging.getLogger("yuyutsava.skills.store_unified")

_SKILLS_TABLE = SearchTable(
    table="skills",
    id_col="name",
    text_col="description",
    extra_cols=("scope", "agent", "name"),
    created_col="updated_ts",
    also_searched=("name",),
)


class SkillSchema(BaseSqliteStore):
    """SQLite DDL owner, word index included."""

    _SCHEMA_VERSION: ClassVar[int] = 2
    _META_TABLE: ClassVar[str] = "skills_meta"
    _SCHEMA_SQL: ClassVar[str] = """
        CREATE TABLE IF NOT EXISTS skills_meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS skills (
            name           TEXT PRIMARY KEY,
            scope          TEXT NOT NULL,
            agent          TEXT,
            description    TEXT NOT NULL,
            body           TEXT NOT NULL,
            requires_tools TEXT NOT NULL DEFAULT '[]',
            source_path    TEXT NOT NULL,
            created_ts     REAL NOT NULL,
            updated_ts     REAL NOT NULL,
            search_words   TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS skills_agent_idx ON skills (agent);
    """

    async def _migrate(self, conn: aiosqlite.Connection) -> None:
        # v1 -> v2: other words a skill can be found by.
        await add_missing_column(conn, "skills", "search_words", "TEXT NOT NULL DEFAULT ''")
        await super()._migrate(conn)
        await SqliteTextSearch(_SKILLS_TABLE).install(conn)


def _agent_filter(agent: str | None, ph: str) -> tuple[str, list]:
    """``agent IS NULL OR agent = ?`` — mirrors ``SkillRegistry.scan(agent)``.

    A skill with ``agent = NULL`` is shared; one with an agent name belongs to
    that agent alone. Scoping is a security-adjacent behaviour (an agent must
    not read another agent's skills), so it is written once.
    """
    if agent:
        return f"AND (agent IS NULL OR agent = {ph})", [agent]
    return "", []


class UnifiedSkillStore(SkillStore):
    """``skills`` index: by meaning where the backend supports it, else by words."""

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
            _SKILLS_TABLE,
            what="skills",
            log=logger,
            embedder=embedder,
            pool=pool,
            min_score=min_score,
        )

    @property
    def supports_semantic_search(self) -> bool:
        """Whether :meth:`search` ranks by meaning rather than word overlap."""
        return self._rows.by_meaning

    # -- writes -------------------------------------------------------------

    async def upsert(self, meta: "SkillMeta", body: str) -> None:
        d = self._d
        now = time.time()
        # Without a vector the row is degraded, not broken: still found by words,
        # and backfill_embeddings repairs it.
        (embedding,) = await self._rows.vectors([meta.description], of=repr(meta.name))

        cols = ["name", "scope", "agent", "description", "body"]
        vals = [f"{d.ph(5)}"]
        params: list[Any] = [meta.name, meta.scope, meta.agent, meta.description, body]
        if d.supports_vectors:
            cols.append("embedding")
            vals.append(f"{d.ph()}::vector")
            params.append(embedding)
        cols += ["requires_tools", "source_path", "search_words", "created_ts", "updated_ts"]
        vals.append(f"{d.json_param()}, {d.ph(2)}, {d.ts_param()}, {d.ts_param()}")
        params += [
            json.dumps(list(meta.requires_tools)),
            str(meta.path),
            meta.search_words,
            now,
            now,
        ]

        updates = ", ".join(
            f"{c} = EXCLUDED.{c}"
            for c in cols
            # created_ts is set once; an update must not reset it.
            if c not in ("name", "created_ts")
        )

        async def _do(conn):
            await conn.execute(
                f"INSERT INTO skills ({', '.join(cols)}) VALUES ({', '.join(vals)}) "
                f"ON CONFLICT (name) DO UPDATE SET {updates}",
                params,
            )

        await d.write(_do)

    # -- reads --------------------------------------------------------------

    async def indexed(self) -> dict[str, tuple[str, str]]:
        async with self._d.reading() as conn:
            cur = await conn.execute("SELECT name, description, search_words FROM skills")
            rows = await cur.fetchall()
        return {r["name"]: (r["description"], r["search_words"]) for r in rows}

    async def search(self, query: str, k: int = 5, agent: str | None = None) -> list[Hit]:
        """Top-k skills for *query*, best first.

        The agent scope holds however the ranking is done, so a store without
        embeddings never returns another agent's skills.
        """
        where, params = _agent_filter(agent, self._d.ph())
        return await self._rows.search(query, k, where=where, params=params)

    async def backfill_embeddings(self, *, batch_size: int = 64, max_rows: int = 2000) -> int:
        """Embed rows indexed without a vector. Returns rows repaired, 0 without vectors."""
        return await self._rows.backfill(batch_size=batch_size, max_rows=max_rows)


def sqlite_skill_store(db_path: Path | None = None) -> UnifiedSkillStore:
    return UnifiedSkillStore(SqliteDialect(SkillSchema(db_path or state_db_path())))


def pg_skill_store(pool, embedder, *, min_score: float = 0.0) -> UnifiedSkillStore:
    return UnifiedSkillStore(
        PostgresDialect(pool), embedder=embedder, pool=pool, min_score=min_score
    )


__all__ = [
    "SkillSchema",
    "UnifiedSkillStore",
    "pg_skill_store",
    "sqlite_skill_store",
]
