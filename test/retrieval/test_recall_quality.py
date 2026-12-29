"""How well word search finds the right item, measured on a fixed set.

``data/recall_set.json`` holds invented memories, notes, tool results and chat
turns (some in Hindi). Each has one question a person might ask weeks later —
half deliberately use other words than the item — the search words a model wrote
when saving it, and the search line a model wrote for the question. The three
were written in separate calls that could not see each other.

On this set Ollama's nomic-embed-text finds the right item in its first five
results for 160 of the 160 English questions and 18 of the 20 Hindi ones. Word
search has to stay close to that, or running without embeddings costs recall.

Run:  .venv/bin/python -m pytest test/retrieval/test_recall_quality.py
"""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path

import aiosqlite

from yuyutsava.retrieval.table import SearchTable
from yuyutsava.retrieval.text import SqliteTextSearch

ITEMS = json.loads((Path(__file__).parent / "data" / "recall_set.json").read_text("utf-8"))
TABLE = SearchTable("items", "item_id", "text")


class RecallQuality(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.conn = await aiosqlite.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        await self.conn.execute(
            "CREATE TABLE items (item_id TEXT PRIMARY KEY, kind TEXT, text TEXT, "
            "search_words TEXT, created_ts REAL DEFAULT 0)"
        )
        self.search = SqliteTextSearch(TABLE)
        await self.search.install(self.conn)

    async def asyncTearDown(self) -> None:
        await self.conn.close()

    async def _found(self, *, saved_words: bool, agent_words: bool) -> dict[str, int]:
        """How many right items are in the first five, in English and in Hindi."""
        await self.conn.execute("DELETE FROM items")
        await self.conn.executemany(
            "INSERT INTO items (item_id, kind, text, search_words) VALUES (?, ?, ?, ?)",
            [
                (str(i), item["kind"], item["text"], item["search_words"] if saved_words else "")
                for i, item in enumerate(ITEMS)
            ],
        )
        found = {"english": 0, "hindi": 0}
        for i, item in enumerate(ITEMS):
            query = item["question"] + (f" {item['agent_query']}" if agent_words else "")
            hits = await self.search.search(
                self.conn, query, 5, where="AND kind = ?", params=[item["kind"]]
            )
            if str(i) in {h.id for h in hits}:
                found["hindi" if item["kind"] == "hindi" else "english"] += 1
        return found

    async def test_recall_the_agent_did_not_ask_for(self) -> None:
        """The user's own words against the text and the words saved with it."""
        found = await self._found(saved_words=True, agent_words=False)
        self.assertGreaterEqual(found["english"], 156, found)
        self.assertGreaterEqual(found["hindi"], 18, found)

    async def test_a_search_the_agent_makes(self) -> None:
        found = await self._found(saved_words=True, agent_words=True)
        self.assertEqual(found, {"english": 160, "hindi": 20})

    async def test_the_saved_words_are_what_makes_it_work(self) -> None:
        """Without them the set must get harder, or it would not be testing them."""
        found = await self._found(saved_words=False, agent_words=False)
        self.assertLess(found["english"], 130, found)


if __name__ == "__main__":
    unittest.main()
