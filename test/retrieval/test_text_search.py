"""The local word index: what it finds, and that it never drifts from its table.

Run:  .venv/bin/python -m pytest test/retrieval/test_text_search.py
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import aiosqlite

from yuyutsava.retrieval.table import SearchTable
from yuyutsava.retrieval.text import SqliteTextSearch
from yuyutsava.retrieval.words import MAX_QUERY_WORDS, overlap, query_words, split_words

BY_ID = SearchTable(
    table="things",
    id_col="thing_id",
    text_col="text",
    extra_cols=("kind",),
    also_searched=("name",),
)
BY_ROW = SearchTable(
    table="parts", id_col="part_id", text_col="text", extra_cols=("kind",), row_key="row_num"
)
TABLES = """
    CREATE TABLE things (thing_id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', kind TEXT,
        text TEXT NOT NULL, search_words TEXT NOT NULL DEFAULT '', created_ts REAL DEFAULT 0);
    CREATE TABLE parts (row_num INTEGER PRIMARY KEY, part_id TEXT, kind TEXT,
        text TEXT NOT NULL, search_words TEXT NOT NULL DEFAULT '', created_ts REAL DEFAULT 0);
"""


class _NoFts5:
    """A connection to an SQLite built without FTS5."""

    def __init__(self, conn) -> None:
        self._conn = conn

    async def execute(self, sql, params=()):
        if "fts5" in sql or "MATCH" in sql:
            raise sqlite3.OperationalError("no such module: fts5")
        return await self._conn.execute(sql, params)

    async def commit(self) -> None:
        await self._conn.commit()


class _Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "s.db"
        self.conn = await self._open()
        await self.conn.executescript(TABLES)

    async def _open(self):
        conn = await aiosqlite.connect(self.path)
        conn.row_factory = aiosqlite.Row
        return conn

    async def asyncTearDown(self) -> None:
        await self.conn.close()
        self._tmp.cleanup()

    async def add(self, table: SearchTable, id_: str, text: str, words: str = "", **more) -> None:
        row = {table.id_col: id_, "text": text, "search_words": words, **more}
        marks = ", ".join("?" for _ in row)
        await self.conn.execute(
            f"INSERT INTO {table.table} ({', '.join(row)}) VALUES ({marks})", tuple(row.values())
        )
        await self.conn.commit()

    async def ids(self, search: SqliteTextSearch, query: str, k: int = 5, **kw) -> list[str]:
        return [h.id for h in await search.search(self.conn, query, k, **kw)]


class Finding(_Base):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.search = SqliteTextSearch(BY_ID)
        await self.search.install(self.conn)

    async def test_the_words_saved_with_a_row_find_it(self) -> None:
        await self.add(BY_ID, "gym", "renewed the gym membership", "fitness centre workout")
        await self.add(BY_ID, "tax", "sent the tax papers", "revenue office forms")
        self.assertEqual(await self.ids(self.search, "which fitness centre do I go to?"), ["gym"])

    async def test_word_endings_do_not_matter(self) -> None:
        await self.add(BY_ID, "a", "invoices are organized by month")
        self.assertEqual(await self.ids(self.search, "organizing an invoice"), ["a"])

    async def test_other_columns_are_searched_and_come_back(self) -> None:
        await self.add(BY_ID, "a", "moves files around", name="tidy-downloads", kind="skill")
        (hit,) = await self.search.search(self.conn, "tidy my downloads", 5)
        self.assertEqual((hit.id, hit.payload, hit.score), ("a", {"kind": "skill"}, 0.0))

    async def test_hindi_words_stay_whole(self) -> None:
        await self.add(BY_ID, "tea", "मुझे बिना चीनी की चाय पसंद है")
        for i, text in enumerate(("बस सुबह आठ बजे चलती है", "दुकान रविवार को बंद है", "फोन नया है")):
            await self.add(BY_ID, f"other{i}", text)
        self.assertEqual(await self.ids(self.search, "चाय कैसी पसंद है"), ["tea"])
        self.assertEqual(await self.ids(self.search, "चा"), [])

    async def test_weak_matches_are_left_out(self) -> None:
        await self.add(BY_ID, "right", "the printer in the study needs magenta toner")
        for i in range(12):
            await self.add(BY_ID, f"weak{i}", f"needs a look on day {i}")
        got = await self.ids(self.search, "which toner needs the study printer")
        self.assertEqual(got, ["right"])

    async def test_a_message_with_nothing_to_look_for_finds_nothing(self) -> None:
        await self.add(BY_ID, "a", "ok, thanks, what about it")
        self.assertEqual(await self.ids(self.search, "ok thanks, what about it?"), [])

    async def test_characters_with_a_meaning_in_the_query_language_are_harmless(self) -> None:
        await self.add(BY_ID, "a", "the report lives in reports/q3.xlsx")
        for query in ('report" OR *', "report NEAR(", "body:report", "report -xlsx ^", "q3.xlsx"):
            with self.subTest(query=query):
                self.assertEqual(await self.ids(self.search, query), ["a"])

    async def test_the_filter_is_applied(self) -> None:
        await self.add(BY_ID, "a", "blue bicycle", kind="fact")
        await self.add(BY_ID, "b", "blue bicycle", kind="summary")
        got = await self.ids(self.search, "bicycle", where="AND kind = ?", params=["summary"])
        self.assertEqual(got, ["b"])

    async def test_equal_matches_come_newest_first(self) -> None:
        await self.add(BY_ID, "old", "blue bicycle", created_ts=1.0)
        await self.add(BY_ID, "new", "blue bicycle", created_ts=2.0)
        self.assertEqual(await self.ids(self.search, "bicycle"), ["new", "old"])


class StayingInStep(_Base):
    """Both ways of keying the index, because each has its own triggers."""

    async def test_edits_and_deletes_reach_the_index(self) -> None:
        for table in (BY_ID, BY_ROW):
            with self.subTest(table=table.table):
                search = SqliteTextSearch(table)
                await search.install(self.conn)
                await self.add(table, "a", "green kettle")
                await self.add(table, "b", "red toaster")
                await self.conn.execute(
                    f"UPDATE {table.table} SET text = 'green teapot' WHERE {table.id_col} = 'a'"
                )
                self.assertEqual(await self.ids(search, "kettle"), [])
                self.assertEqual(await self.ids(search, "teapot"), ["a"])
                await self.conn.execute(
                    f"UPDATE {table.table} SET search_words = 'bread' WHERE {table.id_col} = 'b'"
                )
                self.assertEqual(await self.ids(search, "bread"), ["b"])
                await self.conn.execute(f"DELETE FROM {table.table}")
                self.assertEqual(await self.ids(search, "teapot toaster bread"), [])
                await self.conn.commit()

    async def test_rows_already_there_are_indexed(self) -> None:
        for table in (BY_ID, BY_ROW):
            with self.subTest(table=table.table):
                await self.add(table, "a", "green kettle")
                search = SqliteTextSearch(table)
                await search.install(self.conn)
                self.assertEqual(await self.ids(search, "kettle"), ["a"])

    async def test_installing_again_changes_nothing(self) -> None:
        search = SqliteTextSearch(BY_ID)
        await search.install(self.conn)
        before = self.conn.total_changes
        await search.install(self.conn)
        self.assertEqual(self.conn.total_changes, before)

    async def test_an_index_made_differently_is_rebuilt(self) -> None:
        await SqliteTextSearch(SearchTable("things", "thing_id", "text")).install(self.conn)
        await self.add(BY_ID, "a", "moves files", name="tidy")
        search = SqliteTextSearch(BY_ID)
        await search.install(self.conn)
        self.assertEqual(await self.ids(search, "tidy"), ["a"])


class WithoutFts5(_Base):
    async def test_writes_and_plain_matching_still_work(self) -> None:
        search = SqliteTextSearch(BY_ID)
        await search.install(self.conn)
        plain = _NoFts5(self.conn)
        with self.assertLogs("yuyutsava.retrieval.text", "WARNING"):
            await search.install(plain)
        await self.add(BY_ID, "a", "renewed the membership", "gym fitness")
        hits = await search.search(plain, "gym membership", 5)
        self.assertEqual([h.id for h in hits], ["a"])

    async def test_the_index_catches_up_when_fts5_is_back(self) -> None:
        search = SqliteTextSearch(BY_ID)
        await search.install(self.conn)
        with self.assertLogs("yuyutsava.retrieval.text", "WARNING"):
            await search.install(_NoFts5(self.conn))
        await self.add(BY_ID, "a", "green kettle")
        await search.install(self.conn)
        self.assertEqual(await self.ids(search, "kettle"), ["a"])


class Words(unittest.TestCase):
    def test_a_long_message_keeps_both_ends(self) -> None:
        words = query_words(" ".join(f"word{i}" for i in range(100)))
        self.assertEqual(len(words), MAX_QUERY_WORDS)
        self.assertEqual((words[0], words[-1]), ("word0", "word99"))

    def test_names_joined_by_punctuation_are_split_like_the_index_does(self) -> None:
        self.assertEqual(
            split_words("tool_search in q3.xlsx"), ["tool", "search", "in", "q3", "xlsx"]
        )

    def test_overlap_ignores_order_endings_and_filler(self) -> None:
        self.assertEqual(overlap("the user likes teas", "Teas are what user liked"), 1.0)
        self.assertEqual(overlap("the and", "of it"), 0.0)


if __name__ == "__main__":
    unittest.main()
