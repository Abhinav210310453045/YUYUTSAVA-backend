"""The background worker: bounded, quiet when idle, patient when the model fails."""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from test.support.words import FakeWords
from yuyutsava.daemon import search_words_loop
from yuyutsava.daemon.search_words_loop import SearchWordsLoop


class _Store:
    """*waiting* batches of one row each."""

    def __init__(self, waiting: int) -> None:
        self.waiting = waiting

    async def fill_words(self, write) -> int:
        if not self.waiting:
            return 0
        await write(["a text long enough to ask about"])
        self.waiting -= 1
        return 1


class OneRound(unittest.IsolatedAsyncioTestCase):
    async def test_every_store_is_served(self) -> None:
        stores = [_Store(2), _Store(0), _Store(1)]
        self.assertEqual(await SearchWordsLoop(FakeWords(), stores).fill_once(), 3)
        self.assertEqual([s.waiting for s in stores], [0, 0, 0])

    async def test_a_large_backlog_is_spread_over_rounds(self) -> None:
        words, store = FakeWords(), _Store(100)
        await SearchWordsLoop(words, [store]).fill_once()
        self.assertEqual(len(words.asked), 5)

    async def test_switched_off_asks_nothing(self) -> None:
        store = _Store(3)
        self.assertEqual(await SearchWordsLoop(None, [store]).fill_once(), 0)
        self.assertEqual(store.waiting, 3)


class TheLoop(unittest.IsolatedAsyncioTestCase):
    async def test_it_waits_longer_after_each_failure_and_stops_on_request(self) -> None:
        stop, waits = asyncio.Event(), []

        async def fake_wait(stop_event, seconds) -> bool:
            waits.append(seconds)
            return len(waits) > 4

        loop = SearchWordsLoop(FakeWords(fail=RuntimeError("busy")), [_Store(9)])
        with (
            mock.patch.object(search_words_loop, "_stopped_within", fake_wait),
            self.assertLogs("yuyutsava.daemon.search_words", "WARNING"),
        ):
            await loop.run(stop)
        self.assertEqual(waits, [60, 120, 240, 480, 960])

    async def test_switched_off_it_only_waits_for_the_end(self) -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(SearchWordsLoop(None, []).run(stop))
        await asyncio.sleep(0)
        self.assertFalse(task.done(), "the daemon stops when any of its loops ends")
        stop.set()
        await asyncio.wait_for(task, 1)


if __name__ == "__main__":
    unittest.main()
