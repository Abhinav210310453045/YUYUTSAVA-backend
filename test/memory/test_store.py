"""Unit tests for the SQLite memory store.

Run:  .venv/bin/python -m pytest test/memory/test_store.py
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from yuyutsava.memory.store_unified import MemorySchema, sqlite_memory_store
from yuyutsava.memory.tools import make_memory_tools
from yuyutsava.storage.dialect import SqliteDialect

SIMILAR_FACTS = Path(__file__).parents[1] / "retrieval" / "data" / "similar_facts.json"


class SqliteMemoryStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = sqlite_memory_store(Path(self._tmp.name) / "state.db")

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_add_and_keyword_search(self) -> None:
        await self.store.add(kind="fact", text="User prefers PDFs sorted into ~/Documents/papers")
        await self.store.add(kind="task_outcome", text="Organized downloads folder by file type")
        await self.store.add(kind="preference", text="Reply in a concise tone")

        hits = await self.store.search("organize the downloads folder")
        self.assertTrue(hits)
        self.assertEqual(hits[0].kind, "task_outcome")

    async def test_kind_filter(self) -> None:
        await self.store.add(kind="fact", text="project yuyutsava uses postgres")
        await self.store.add(kind="summary", text="postgres migration completed in session 3")

        hits = await self.store.search("postgres", kinds=("summary",))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].kind, "summary")

    async def test_invalid_kind_coerced_to_fact(self) -> None:
        mid = await self.store.add(kind="weird", text="something")
        self.assertTrue(mid.startswith("mem_"))
        hits = await self.store.search("something")
        self.assertEqual(hits[0].kind, "fact")

    async def test_no_match_returns_empty(self) -> None:
        self.assertEqual(await self.store.search("zzz unfindable"), [])


class _V1Schema(MemorySchema):
    """The table as version 1 made it: no search words, no index."""

    _SCHEMA_VERSION = 1
    _SCHEMA_SQL = MemorySchema._SCHEMA_SQL.replace(
        "created_ts       REAL NOT NULL,\n            search_words     TEXT NOT NULL DEFAULT ''",
        "created_ts       REAL NOT NULL",
    )

    async def _migrate(self, conn) -> None:
        return None


class ExistingDatabase(unittest.IsolatedAsyncioTestCase):
    async def test_memories_saved_before_the_index_are_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.db"

            async def insert(conn):
                await conn.execute(
                    "INSERT INTO memories (memory_id, kind, text, created_ts) "
                    "VALUES ('mem_1', 'fact', 'The accountant is Priya', 1.0)"
                )

            await SqliteDialect(_V1Schema(path)).write(insert)
            store = sqlite_memory_store(path)
            self.assertEqual([h.memory_id for h in await store.search("accountant")], ["mem_1"])
            await store.add(kind="fact", text="The dentist is Omar", search_words="teeth doctor")
            self.assertEqual([h.text for h in await store.search("teeth")], ["The dentist is Omar"])


class SimilarMemories(unittest.IsolatedAsyncioTestCase):
    """A memory that looks like another is never dropped, and never saved unasked."""

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = sqlite_memory_store(Path(self._tmp.name) / "state.db", dedup_threshold=0.97)
        tools = {t.name: t for t in make_memory_tools(self.store)}
        self.save, self.search = tools["mem_save"], tools["mem_search"]

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def kept(self) -> set[str]:
        return {h.text for h in await self.store.search("dog called Rex Max", 10)}

    async def test_the_agent_is_asked_about_a_changed_fact(self) -> None:
        await self.save.ainvoke({"text": "The user's dog is called Rex"})
        answer = await self.save.ainvoke({"text": "The user's dog is called Max"})
        self.assertIn("Not saved yet", answer)
        self.assertIn("The user's dog is called Rex", answer)
        self.assertEqual(await self.kept(), {"The user's dog is called Rex"})

    async def test_replacing_drops_the_old_one(self) -> None:
        old = await self.store.add(kind="fact", text="The user's dog is called Rex")
        await self.save.ainvoke({"text": "The user's dog is called Max", "replaces": old})
        self.assertEqual(await self.kept(), {"The user's dog is called Max"})

    async def test_keeping_both(self) -> None:
        await self.save.ainvoke({"text": "The user's dog is called Rex"})
        await self.save.ainvoke({"text": "The user's dog is called Max", "replaces": "none"})
        self.assertEqual(len(await self.kept()), 2)

    async def test_the_same_text_is_not_saved_twice(self) -> None:
        for expected in ("saved mem_", "already saved"):
            answer = await self.save.ainvoke({"text": "The user's dog is called Rex"})
            self.assertTrue(answer.startswith(expected), answer)

    async def test_fact_and_preference_are_compared_with_each_other(self) -> None:
        await self.save.ainvoke({"text": "The user drinks tea without sugar", "kind": "fact"})
        answer = await self.save.ainvoke(
            {"text": "The user drinks tea without any sugar", "kind": "preference"}
        )
        self.assertIn("Not saved yet", answer)

    async def test_search_words_find_it_and_are_not_shown(self) -> None:
        await self.save.ainvoke(
            {"text": "Renewed the gym membership", "search_words": "fitness centre workout"}
        )
        answer = await self.search.ainvoke({"query": "fitness centre"})
        self.assertEqual(answer, "- [fact] Renewed the gym membership")

    async def test_the_measured_set(self) -> None:
        """Every changed fact asks, most reworded copies do, unrelated facts do not."""
        facts = json.loads(SIMILAR_FACTS.read_text("utf-8"))
        for i, fact in enumerate(facts):
            await self.store.add(kind="fact", text=fact["text"])
            close = await self.store.similar(facts[(i + 1) % len(facts)]["text"], "fact")
            if i + 1 < len(facts):
                self.assertEqual(close, [])
        asked = {
            how: sum([bool(await self.store.similar(f[how], "fact")) for f in facts])
            for how in ("changed", "same")
        }
        self.assertEqual(asked["changed"], len(facts))
        self.assertGreaterEqual(asked["same"], 54, asked)


if __name__ == "__main__":
    unittest.main()
