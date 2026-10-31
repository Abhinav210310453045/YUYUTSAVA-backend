"""The chat home's headline and starters.

Two things are at stake. This is the first screen people see, so nothing here may
fail it or slow it. And it is the one model call nobody asked for, so it has to
stay rare: a bug that calls the model on every open costs money without showing
anything wrong.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace

from yuyutsava.conversation.starters import (
    CACHE_KEY,
    MAX_AGE_SEC,
    RETRY_AFTER_SEC,
    StarterService,
    from_data,
    parse_reply,
)

GOOD = json.dumps(
    {
        "headline": "The tensor report is nearly done.",
        "starters": ["Finish the tensor report", "Check GPU prices", "Plan today"],
    }
)


class Prefs:
    def __init__(self) -> None:
        self.values: dict = {}

    async def get(self, key, default=None):
        return self.values.get(key, default)

    async def set(self, key, value) -> None:
        self.values[key] = value


class Sessions:
    def __init__(self, titles: list[str]) -> None:
        self.titles = titles

    async def list(self, **_kwargs):
        return [SimpleNamespace(title=t, message_count=2) for t in self.titles]


class Board:
    def __init__(self, titles: list[str]) -> None:
        self.titles = titles

    async def query_board(self, **_kwargs):
        return [SimpleNamespace(title=t) for t in self.titles]


class Model:
    def __init__(self, reply: str = GOOD, raises: Exception | None = None) -> None:
        self.reply = reply
        self.raises = raises
        self.calls: list = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if self.raises is not None:
            raise self.raises
        return SimpleNamespace(content=self.reply)


class Models:
    def __init__(self, model: Model) -> None:
        self._model = model
        self.asked_for: list[str] = []

    def model(self, task: str, **_kwargs):
        self.asked_for.append(task)
        return self._model

    def target(self, _task: str):
        return SimpleNamespace(model="m", provider="p")


class Case(unittest.IsolatedAsyncioTestCase):
    def service(self, *, titles=("Tensor report",), todos=("Book plumber",), model=None, now=None):
        self.now = now if now is not None else [10_000.0]
        self.prefs = Prefs()
        self.llm = model or Model()
        self.models = Models(self.llm)
        return StarterService(
            prefs=self.prefs,
            sessions=Sessions(list(titles)),
            board=Board(list(todos)),
            models=self.models,
            clock=lambda: self.now[0],
        )

    @staticmethod
    async def settle(service: StarterService) -> None:
        if service._writing is not None:
            await service._writing
        await asyncio.sleep(0)


class Serving(Case):
    async def test_the_home_opens_at_once_while_the_text_is_written(self) -> None:
        service = self.service()
        first = await service.current()
        self.assertEqual(first.headline, "Book plumber is still open.")
        self.assertTrue(first.refreshing, "the app is told to ask again")
        await self.settle(service)

        second = await service.current()
        self.assertEqual(second.headline, "The tensor report is nearly done.")
        self.assertFalse(second.refreshing)

    async def test_it_uses_the_small_task_model(self) -> None:
        service = self.service()
        await service.current()
        await self.settle(service)
        self.assertEqual(self.models.asked_for, ["compaction"])

    async def test_the_model_is_only_called_once_in_six_hours(self) -> None:
        service = self.service()
        for _ in range(5):
            await service.current()
            await self.settle(service)
        self.assertEqual(len(self.llm.calls), 1)

    async def test_several_opens_at_once_make_one_call(self) -> None:
        service = self.service()
        await asyncio.gather(*(service.current() for _ in range(5)))
        await self.settle(service)
        self.assertEqual(len(self.llm.calls), 1)

    async def test_it_refreshes_after_six_hours_showing_the_old_text_meanwhile(self) -> None:
        service = self.service()
        await service.current()
        await self.settle(service)
        self.now[0] += MAX_AGE_SEC + 1
        stale = await service.current()
        self.assertEqual(stale.headline, "The tensor report is nearly done.")
        self.assertTrue(stale.refreshing)
        await self.settle(service)
        self.assertEqual(len(self.llm.calls), 2)

    async def test_a_new_user_costs_nothing(self) -> None:
        service = self.service(titles=(), todos=())
        shown = await service.current()
        await self.settle(service)
        self.assertEqual(self.llm.calls, [], "nothing to write about yet")
        self.assertFalse(shown.refreshing)
        self.assertEqual(shown.headline, "What should we work on?")
        self.assertEqual(len(shown.starters), 3)


class Failing(Case):
    async def test_a_failed_call_is_not_repeated_on_every_open(self) -> None:
        service = self.service(model=Model(raises=RuntimeError("provider down")))
        for _ in range(5):
            shown = await service.current()
            await self.settle(service)
        self.assertEqual(len(self.llm.calls), 1)
        self.assertEqual(shown.headline, "Book plumber is still open.")
        self.assertFalse(shown.refreshing, "the app stops asking too")

    async def test_it_tries_again_later(self) -> None:
        service = self.service(model=Model(raises=RuntimeError("provider down")))
        await service.current()
        await self.settle(service)
        self.now[0] += RETRY_AFTER_SEC + 1
        await service.current()
        await self.settle(service)
        self.assertEqual(len(self.llm.calls), 2)

    async def test_a_reply_that_is_not_json_changes_nothing(self) -> None:
        service = self.service(model=Model(reply="Sure! Here are some ideas."))
        await service.current()
        await self.settle(service)
        self.assertNotIn(CACHE_KEY, self.prefs.values)

    async def test_broken_stores_still_give_a_home_screen(self) -> None:
        service = self.service()
        service._sessions = None
        shown = await service.current()
        self.assertEqual(shown.headline, "What should we work on?")
        self.assertEqual(self.llm.calls, [])

    async def test_a_corrupt_cache_entry_is_ignored(self) -> None:
        service = self.service()
        self.prefs.values[CACHE_KEY] = "junk"
        shown = await service.current()
        self.assertEqual(shown.headline, "Book plumber is still open.")
        await self.settle(service)


class Usage(Case):
    async def test_the_call_lands_in_the_ledger(self) -> None:
        rows: list = []

        class Ledger:
            async def add(self, row) -> None:
                rows.append(row)

        from langchain_core.messages import AIMessage  # noqa: PLC0415

        class Billed(Model):
            async def ainvoke(self, messages):
                self.calls.append(messages)
                return AIMessage(
                    content=GOOD,
                    usage_metadata={"input_tokens": 90, "output_tokens": 20, "total_tokens": 110},
                )

        service = self.service(model=Billed())
        service._usage = Ledger()
        await service.current()
        await self.settle(service)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].role, "starters")
        self.assertEqual((rows[0].input_tokens, rows[0].output_tokens), (90, 20))


class Plain(unittest.TestCase):
    def test_with_nothing_to_go_on(self) -> None:
        self.assertEqual(from_data([], []).headline, "What should we work on?")
        self.assertEqual(len(from_data([], []).starters), 3)

    def test_always_three_starters(self) -> None:
        for recent, todos in (([], []), (["a"], []), ([], ["b"]), (["a"], ["b"])):
            self.assertEqual(len(from_data(recent, todos).starters), 3, (recent, todos))

    def test_one_todo_reads_as_one(self) -> None:
        self.assertIn("Review my 1 active TODO", from_data([], ["x"]).starters)
        self.assertIn("Review my 2 active TODOs", from_data([], ["x", "y"]).starters)

    def test_a_long_title_is_cut(self) -> None:
        shown = from_data(["word " * 40], [])
        self.assertLessEqual(len(shown.headline), 80)
        self.assertLessEqual(len(shown.starters[0]), 48)


class Parsing(unittest.TestCase):
    def test_a_good_reply(self) -> None:
        self.assertEqual(len(parse_reply(GOOD).starters), 3)

    def test_json_inside_a_code_fence(self) -> None:
        self.assertIsNotNone(parse_reply(f"```json\n{GOOD}\n```"))

    def test_extra_starters_are_dropped(self) -> None:
        body = {"headline": "h", "starters": ["a", "b", "c", "d"]}
        self.assertEqual(parse_reply(json.dumps(body)).starters, ["a", "b", "c"])

    def test_replies_that_are_refused(self) -> None:
        for reply in (
            "no json",
            "{broken",
            "[1, 2]",
            json.dumps({"headline": "h"}),
            json.dumps({"headline": "", "starters": ["a", "b", "c"]}),
            json.dumps({"headline": "h", "starters": ["a", "b"]}),
            json.dumps({"headline": "h", "starters": "abc"}),
        ):
            self.assertIsNone(parse_reply(reply), reply)
