"""Recall of board notes, on SQLite and on Postgres. Never the user's own board."""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test.support.pg import pg_dsn, requires_pg
from test.support.words import FakeWords
from yuyutsava.storage.backend import StorageSettings
from yuyutsava.storage.pg.pool import PgPool
from yuyutsava.todoboard.exchange import TodoExchange
from yuyutsava.todoboard.recall import TodoNoteInjector, pg_note_index, sqlite_note_index
from yuyutsava.todoboard.store_unified import pg_todo_store, sqlite_todo_store


class _NoteRecall:
    """Behaviour both databases must agree on. ``self.board`` has an index."""

    async def _filled(self) -> None:
        """Other cards, so a word is worth something when it matches."""
        card = await self.board.add_card("Errands")
        self.cards.append(card.card_id)
        for body in ("Buy stamps", "Return the library books", "Call the plumber", "Oil the door"):
            await self.board.add_note(card.card_id, body)

    async def _card(self, title: str, note: str, search_words: str = ""):
        card = await self.board.add_card(title, note=note, note_search_words=search_words)
        self.cards.append(card.card_id)
        return card

    async def _find(self, query: str, card_id: str | None = None) -> list[str]:
        # Indexing runs in the background; boot sync is the same work, awaited.
        await self.board.note_index.sync(self.board)
        return [h.text for h in await self.board.search_notes(query, card_id=card_id)]

    async def test_a_note_is_found_from_any_card(self) -> None:
        await self._filled()
        card = await self._card("Kitchen", f"Decided on oak worktops {self.mark}")
        self.assertEqual(await self._find("oak worktops"), [f"Decided on oak worktops {self.mark}"])
        self.assertEqual(await self._find("stamps", card_id=card.card_id), [])

    async def test_the_agents_search_words_find_it(self) -> None:
        await self._filled()
        await self._card("Kitchen", f"Decided on oak {self.mark}", "timber countertop renovation")
        self.assertEqual(await self._find("countertop"), [f"Decided on oak {self.mark}"])

    async def test_an_edited_note_is_found_by_its_new_text_only(self) -> None:
        await self._filled()
        card = await self._card("Kitchen", "Decided on oak worktops")
        await self._find("oak")
        note = (await self.board.get_card(card.card_id)).notes[0]
        edited = await self.board.update_note(note.note_id, "Decided on granite worktops")
        await self.board.note_index.index_note(edited, replace=True)
        self.assertEqual(await self._find("granite"), ["Decided on granite worktops"])
        self.assertEqual(await self._find("oak", card_id=card.card_id), [])

    async def test_a_deleted_note_or_card_is_gone_from_recall(self) -> None:
        await self._filled()
        kitchen = await self._card("Kitchen", "Decided on oak worktops")
        garden = await self._card("Garden", "Order lavender seedlings")
        await self._find("oak")
        note = (await self.board.get_card(kitchen.card_id)).notes[0]
        await self.board.delete_note(note.note_id)
        await self.board.delete_card(garden.card_id)
        self.assertEqual(await self._find("oak worktops"), [])
        self.assertEqual(await self._find("lavender seedlings"), [])

    async def test_a_note_the_user_typed_gets_search_words_once_settled(self) -> None:
        await self._filled()
        card = await self._card("Health", "The gym opens at six thirty")
        self.assertEqual(await self._find("fitness", card_id=card.card_id), [])
        words = FakeWords({"gym": "fitness centre workout"})
        await self.board.note_index.fill_words(words)
        self.assertEqual(words.asked, [], "a note still being edited was asked about")
        with mock.patch.object(time, "time", return_value=time.time() + 120):
            while await self.board.note_index.fill_words(words):
                pass
        self.assertEqual(await self._find("fitness"), ["The gym opens at six thirty"])

    async def test_the_injected_block_names_the_card(self) -> None:
        await self._filled()
        card = await self._card("Kitchen", "Decided on oak worktops")
        await self._find("oak")
        block = await TodoNoteInjector(self.board.note_index).build_block("which oak did we pick?")
        self.assertIn(f"[{card.card_id}] Decided on oak worktops", block)


class OnSqlite(_NoteRecall, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        # A note is indexed in the background, which can outlast the test and still
        # be writing beside the database when its folder goes.
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"YUYUTSAVA_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.mark, self.cards = "for the kitchen", []
        self.db = Path(tmp.name) / "state.db"
        self.board = TodoExchange(sqlite_todo_store(self.db), note_index=sqlite_note_index(self.db))

    async def test_a_board_written_by_an_older_version_is_indexed_at_boot(self) -> None:
        old = TodoExchange(sqlite_todo_store(self.db))
        await old.add_card("Kitchen", note="Decided on oak worktops")
        self.assertEqual(await self._find("oak worktops"), ["Decided on oak worktops"])

    async def test_a_note_deleted_while_it_is_indexed_leaves_nothing(self) -> None:
        card = await self.board.add_card("Kitchen", note="Decided on oak worktops")
        note = card.notes[0]
        await asyncio.sleep(0)
        await self.board.delete_note(note.note_id)
        await self.board.note_index.index_note(note, replace=True)
        self.assertEqual(await self.board.search_notes("oak worktops"), [])


@requires_pg
class OnPostgres(_NoteRecall, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"YUYUTSAVA_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.mark, self.cards = f"m{id(self)}", []
        self.pool = PgPool(StorageSettings(backend="postgres", pg_dsn=pg_dsn()))
        await self.pool.open()
        self.board = TodoExchange(pg_todo_store(self.pool), note_index=pg_note_index(self.pool))

    async def asyncTearDown(self) -> None:
        async with self.pool.connection() as conn:
            for card_id in self.cards:
                await conn.execute("DELETE FROM todo_cards WHERE card_id = %s", (card_id,))
        await self.pool.close()


if __name__ == "__main__":
    unittest.main()
