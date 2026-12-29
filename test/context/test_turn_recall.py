"""Recall of a conversation's own earlier turns, on SQLite and on Postgres.

What must hold on both: an old turn is found, nothing the model can already see
is repeated, a turn is indexed once however many paths deliver it, and nothing
here can break a turn. Embeddings are left out, so this is recall by words.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from test.support.pg import pg_dsn, requires_pg
from test.support.words import FakeWords
from yuyutsava.context import conversation_injector
from yuyutsava.context.conversation_injector import ConversationInjector
from yuyutsava.context.transcript_index import (
    TranscriptIndex,
    pg_transcript_index,
    sqlite_transcript_index,
)
from yuyutsava.context.transcript_store_unified import (
    TranscriptSchema,
    pg_transcript_store,
    sqlite_transcript_store,
)
from yuyutsava.storage.backend import StorageSettings
from yuyutsava.storage.dialect import PostgresDialect, SqliteDialect
from yuyutsava.storage.pg.pool import PgPool
from yuyutsava.storage.voice_store_unified import pg_voice_store, sqlite_voice_store

_SMALL_TALK = [
    "Good morning, how did you sleep?",
    "Please keep the replies short today.",
    "The weather looks fine for a walk.",
    "Remind me to water the plants later.",
]


def _said(thread: str, *texts: str) -> list:
    """Messages with stable ids, user and assistant in turn."""
    return [
        (HumanMessage if n % 2 == 0 else AIMessage)(content=text, id=f"{thread}-m{n}")
        for n, text in enumerate(texts)
    ]


class _TurnRecall:
    """Behaviour both databases must agree on. ``self.make(words=…)`` builds one."""

    def tid(self, name: str) -> str:
        return f"turns-{name}-{os.getpid()}-{id(self)}"

    async def _ids(self, index: TranscriptIndex, query: str, thread: str, *in_view: str) -> list:
        hits = await index.search(query, 5, {"thread_id": thread, "in_view": in_view})
        return [h.text for h in hits]

    async def _indexed(self, index: TranscriptIndex, thread: str, *texts: str) -> list:
        messages = _said(thread, *texts)
        index.index_messages(thread, messages)
        await index.drain()
        return messages

    async def test_an_old_turn_is_found_and_says_who_spoke(self) -> None:
        index, thread = self.make(), self.tid("found")
        await self._indexed(index, thread, "The gate code is 4417.", *_SMALL_TALK)
        hits = await index.search("what is the gate code", 5, {"thread_id": thread})
        self.assertEqual(hits[0].text, "The gate code is 4417.")
        self.assertEqual(hits[0].payload["role"], "user")

    async def test_other_conversations_stay_out(self) -> None:
        index = self.make()
        await self._indexed(index, self.tid("a"), "The gate code is 4417.", *_SMALL_TALK)
        self.assertEqual(await self._ids(index, "gate code", self.tid("b")), [])

    async def test_turns_in_view_are_not_repeated(self) -> None:
        index, thread = self.make(), self.tid("view")
        said = await self._indexed(
            index, thread, "The gate code is 4417.", *_SMALL_TALK, "The gate code changed to 9120."
        )
        found = await self._ids(index, "gate code", thread, said[-1].id)
        self.assertEqual(found, ["The gate code is 4417."])

    async def test_tool_results_and_summaries_are_not_turns(self) -> None:
        index, thread = self.make(), self.tid("prose")
        index.index_messages(
            thread,
            [
                ToolMessage(content="gate code 4417", id="t1", tool_call_id="c1"),
                AIMessage(content="", id="a1"),
                HumanMessage(
                    content="Here is a summary: the gate code is 4417",
                    id="s1",
                    additional_kwargs={"lc_source": "summarization"},
                ),
            ],
        )
        await index.drain()
        self.assertEqual(await self._ids(index, "gate code", thread), [])

    async def test_a_resumed_chat_recalls_what_was_recorded_before(self) -> None:
        thread = self.tid("resume")
        said = _said(thread, "The gate code is 4417.", *_SMALL_TALK)
        await self.transcripts.put_messages(thread, said)
        await self.voice.put_message(thread, role="user", text="My locker number is 88.")
        # The same turn, typed and spoken: recorded in both tables, recalled once.
        await self.voice.put_message(thread, role="user", text="The gate code is 4417.")
        index = self.make()
        await index.ensure_backfilled(thread)
        self.assertEqual(await self._ids(index, "gate code", thread), ["The gate code is 4417."])
        self.assertEqual(
            await self._ids(index, "locker number", thread), ["My locker number is 88."]
        )

    async def test_a_turn_arriving_twice_at_once_is_indexed_once(self) -> None:
        index, thread = self.make(), self.tid("twice")
        said = _said(thread, "The gate code is 4417.", *_SMALL_TALK)
        await self.transcripts.put_messages(thread, said)
        index.index_messages(thread, said)
        index.index_messages(thread, said)
        await asyncio.gather(index.ensure_backfilled(thread), index.ensure_backfilled(thread))
        await index.drain()
        self.assertEqual(await self._ids(index, "gate code", thread), ["The gate code is 4417."])

    async def test_evicted_turns_get_search_words_and_the_rest_do_not(self) -> None:
        words = FakeWords({"gym": "fitness centre workout exercise"})
        index, thread = self.make(words=words), self.tid("evicted")
        said = await self._indexed(index, thread, "The gym opens at six thirty.", *_SMALL_TALK)
        self.assertEqual(await self._ids(index, "fitness centre", thread), [])
        index.left_view(thread, [said[-1].id])
        await index.drain()
        self.assertEqual(
            await self._ids(index, "fitness centre", thread), ["The gym opens at six thirty."]
        )
        self.assertNotIn(said[-1].content, [t for batch in words.asked for t in batch])

    async def test_no_row_is_asked_about_twice(self) -> None:
        words = FakeWords()
        index, thread = self.make(words=words), self.tid("once")
        await self._indexed(index, thread, "The gym opens at six thirty.", *_SMALL_TALK)
        for _ in range(2):
            index.left_view(thread, [])
            await index.drain()
        self.assertEqual(len(words.asked), 1)

    async def test_a_failing_model_costs_only_the_search_words(self) -> None:
        index = self.make(words=FakeWords(fail=RuntimeError("quota")))
        thread = self.tid("fails")
        await self._indexed(index, thread, "The gym opens at six thirty.", *_SMALL_TALK)
        with self.assertLogs("yuyutsava.context.transcript_index", "WARNING") as logs:
            index.left_view(thread, [])
            await index.drain()
        self.assertIn("quota", logs.output[0])
        self.assertEqual(await self._ids(index, "gym", thread), ["The gym opens at six thirty."])

    async def test_turns_of_an_open_chat_wait_for_their_search_words(self) -> None:
        words = FakeWords({"gym": "fitness centre"})
        index, thread = self.make(), self.tid("age")
        await self._indexed(index, thread, "The gym opens at six thirty.", *_SMALL_TALK)
        await index.fill_words(words)
        self.assertNotIn("The gym opens at six thirty.", [t for b in words.asked for t in b])
        with mock.patch.object(time, "time", return_value=time.time() + 7_200):
            while await index.fill_words(words):
                pass
        self.assertIn("The gym opens at six thirty.", [t for b in words.asked for t in b])


class OnSqlite(_TurnRecall, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "state.db"
        self.transcripts = sqlite_transcript_store(self.db)
        self.voice = sqlite_voice_store(self.db)

    def make(self, words=None) -> TranscriptIndex:
        return sqlite_transcript_index(
            self.db, transcripts=self.transcripts, voice=self.voice, words=words
        )

    async def test_an_unreadable_database_does_not_break_the_turn(self) -> None:
        self.db.write_bytes(b"this is not a database, but it is long enough to be read as one" * 9)
        index = self.make()
        with self.assertLogs("yuyutsava.context.transcript_index", "WARNING"):
            await index.ensure_backfilled("t")
            self.assertEqual(await index.search("anything", 3, {"thread_id": "t"}), [])


@requires_pg
class OnPostgres(_TurnRecall, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = PgPool(StorageSettings(backend="postgres", pg_dsn=pg_dsn()))
        await self.pool.open()
        self.transcripts = pg_transcript_store(self.pool)
        self.voice = pg_voice_store(self.pool)

    async def asyncTearDown(self) -> None:
        async with self.pool.connection() as conn:
            for table in ("transcript_chunks", "transcript_messages", "voice_messages", "threads"):
                await conn.execute(
                    f"DELETE FROM {table} WHERE thread_id LIKE %s", (f"turns-%-{id(self)}",)
                )
        await self.pool.close()

    def make(self, words=None) -> TranscriptIndex:
        return pg_transcript_index(
            self.pool, transcripts=self.transcripts, voice=self.voice, words=words
        )

    async def test_an_unreachable_embedder_is_one_line_and_the_turn_is_kept(self) -> None:
        class _Unreachable:
            async def embed(self, texts, *, mode):
                raise httpx.ConnectError("connection refused")

        index = TranscriptIndex(
            PostgresDialect(self.pool),
            transcripts=self.transcripts,
            voice=self.voice,
            embedder=_Unreachable(),
            pool=self.pool,
        )
        with self.assertLogs("yuyutsava.context.transcript_index", "WARNING") as logs:
            await self._indexed(index, self.tid("down"), "The gate code is 4417.", *_SMALL_TALK)
        self.assertEqual(len(logs.records), 1)
        self.assertIsNone(logs.records[0].exc_info, "a handled failure printed a traceback")
        self.assertEqual(
            await self._ids(index, "gate code", self.tid("down")), ["The gate code is 4417."]
        )


class TheInjectedBlock(unittest.IsolatedAsyncioTestCase):
    async def test_it_carries_what_the_model_cannot_see(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "state.db"
            transcripts = sqlite_transcript_store(db)
            said = _said("t", "The gate code is 4417.", *_SMALL_TALK, "What was the gate code?")
            await transcripts.put_messages("t", said)
            index = sqlite_transcript_index(
                db, transcripts=transcripts, voice=sqlite_voice_store(db)
            )
            injector = ConversationInjector(index)
            with mock.patch.object(
                conversation_injector, "thread_id_from_runtime", return_value="t"
            ):
                block = await injector.build_history_block(said[-1].content, [said[-1].id])
                nothing = await injector.build_history_block(said[-1].content, [m.id for m in said])
        self.assertIn("- user: The gate code is 4417.", block)
        self.assertNotIn("What was the gate code?", block)
        self.assertEqual(nothing, "")


class Drain(unittest.IsolatedAsyncioTestCase):
    """Writes finish before the database closes, and a stuck one cannot hold it up."""

    class _Slow(SqliteDialect):
        """Reads that take *delay* seconds."""

        delay = 0.0

        def reading(self):
            return _After(self.delay, super().reading())

    def _index(self, tmp: str, delay: float) -> TranscriptIndex:
        db = Path(tmp) / "state.db"
        dialect = self._Slow(TranscriptSchema(db))
        dialect.delay = delay
        return TranscriptIndex(
            dialect, transcripts=sqlite_transcript_store(db), voice=sqlite_voice_store(db)
        )

    async def test_outstanding_writes_are_awaited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = self._index(tmp, 0.05)
            index.index_messages("t", _said("t", "The gate code is 4417.", *_SMALL_TALK))
            await index.drain()
            self.assertEqual(len(await index.search("gate code", 5, {"thread_id": "t"})), 1)

    async def test_a_stuck_one_is_cancelled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = self._index(tmp, 60)
            index.index_messages("t", _said("t", "The gate code is 4417."))
            await asyncio.wait_for(index.drain(timeout=0.1), 2)

    async def test_nothing_outstanding_returns_at_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            await asyncio.wait_for(self._index(tmp, 0).drain(), 1)


class _After:
    """An async context manager that waits before entering *inner*."""

    def __init__(self, delay: float, inner) -> None:
        self._delay, self._inner = delay, inner

    async def __aenter__(self):
        await asyncio.sleep(self._delay)
        return await self._inner.__aenter__()

    async def __aexit__(self, *exc):
        return await self._inner.__aexit__(*exc)


if __name__ == "__main__":
    unittest.main()
