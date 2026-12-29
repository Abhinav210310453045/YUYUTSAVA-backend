"""``retrying``: a call is made again while waiting can fix it, and never after a word is out.

A fake base fails a scripted number of times, with the sleeps patched out. What the
real SDKs do with it is in ``test/llm/fake_wire/test_failures_on_the_wire.py``.

Run:  .venv/bin/python -m pytest test/llm/test_retrying.py
"""

from __future__ import annotations

import asyncio
import os
import unittest
from collections.abc import Awaitable, Callable
from typing import Any
from unittest import mock

from google.api_core import exceptions as google

from yuyutsava.llm.quirks import retrying as quirk
from yuyutsava.llm.quirks.retrying import (
    LADDER,
    LONG,
    NONE,
    QUICK,
    Waiting,
    add_wait_listener,
    patience,
    retrying,
    wait_before,
)
from yuyutsava.llm.trouble import Kind, Trouble

BUSY = google.ResourceExhausted("429 quota")


class _Base:
    """A chat model that fails *times* times, then answers with *chunks*."""

    model_name = "fake-gemini"

    def __init__(self, times: int = 0, exc: Exception = BUSY, breaks_after_one: bool = False):
        self.times, self.exc, self.breaks_after_one = times, exc, breaks_after_one
        self.attempts = 0

    def _answer(self) -> list[str]:
        self.attempts += 1
        if self.attempts <= self.times:
            raise self.exc
        return ["a", "b"]

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        for i, chunk in enumerate(self._answer()):
            if i and self.breaks_after_one:
                raise self.exc
            yield chunk

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        for i, chunk in enumerate(self._answer()):
            if i and self.breaks_after_one:
                raise self.exc
            yield chunk

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        return self._answer()

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return self._answer()


class _FromItsOwnStream(_Base):
    """As ``ChatOpenAI`` does when told to stream: one wrapped method calls another."""

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        return [chunk async for chunk in self._astream(messages)]


async def _astream(model: Any) -> list[str]:
    return [chunk async for chunk in model._astream([])]


async def _agenerate(model: Any) -> list[str]:
    return await model._agenerate([])


async def _stream(model: Any) -> list[str]:
    return list(model._stream([]))


async def _generate(model: Any) -> list[str]:
    return model._generate([])


WAYS: tuple[Callable[[Any], Awaitable[list[str]]], ...] = (
    _astream,
    _stream,
    _agenerate,
    _generate,
)


class _Retrying(unittest.TestCase):
    """Sleeps are recorded, not slept, and move the clock."""

    def setUp(self) -> None:
        self.waits: list[float] = []
        self.clock = 0.0

        def sleep(seconds: float) -> None:
            self.waits.append(seconds)
            self.clock += seconds

        async def asleep(seconds: float) -> None:
            sleep(seconds)

        unset = {"VERTEX_MAX_RETRIES": "", "VERTEX_RETRY_BUDGET_SEC": ""}
        for patched in (
            mock.patch.object(quirk, "_asleep", asleep),
            mock.patch.object(quirk, "_sleep", sleep),
            mock.patch.object(quirk, "_now", lambda: self.clock),
            mock.patch.dict(os.environ, unset),
        ):
            patched.start()
            self.addCleanup(patched.stop)

    def run_all(self, way: Any, model: Any) -> list[str]:
        self.waits.clear()
        return asyncio.run(way(model))


class WhatIsTriedAgain(_Retrying):
    def test_a_busy_model_whichever_way_it_is_called(self) -> None:
        for way in WAYS:
            with self.subTest(way.__name__):
                model = retrying(_Base)(times=2)
                self.assertEqual(self.run_all(way, model), ["a", "b"])
                self.assertEqual((model.attempts, len(self.waits)), (3, 2))

    def test_not_a_refusal_or_a_bug(self) -> None:
        for exc in (google.PermissionDenied("no"), google.InvalidArgument("bad"), ValueError("x")):
            for way in WAYS:
                with self.subTest(way.__name__, exc=exc):
                    model = retrying(_Base)(times=1, exc=exc)
                    with self.assertRaises(type(exc)):
                        self.run_all(way, model)
                    self.assertEqual((model.attempts, self.waits), (1, []))

    def test_not_once_a_word_is_out(self) -> None:
        for way in (_astream, _stream):
            with self.subTest(way.__name__):
                model = retrying(_Base)(breaks_after_one=True)
                with self.assertRaises(google.ResourceExhausted):
                    self.run_all(way, model)
                self.assertEqual((model.attempts, self.waits), (1, []))

    def test_an_sdk_that_calls_its_own_stream_does_not_multiply(self) -> None:
        model = retrying(_FromItsOwnStream)(times=99)
        with patience(QUICK), self.assertRaises(google.ResourceExhausted):
            self.run_all(_agenerate, model)
        self.assertEqual(model.attempts, 2)


class HowLong(_Retrying):
    def _give_up(self, model: Any) -> None:
        with self.assertRaises(google.ResourceExhausted):
            self.run_all(_astream, model)

    def test_a_watched_chat_gets_one_quick_second_try(self) -> None:
        model = retrying(_Base)(times=99)
        with patience(QUICK):
            self._give_up(model)
        self.assertEqual(model.attempts, 2)
        self.assertLess(sum(self.waits), 1.5)

    def test_a_caller_that_waits_itself_gets_the_error_at_once(self) -> None:
        model = retrying(_Base)(times=99)
        with patience(NONE):
            self._give_up(model)
        self.assertEqual((model.attempts, self.waits), (1, []))

    def test_background_work_waits_out_a_busy_spell(self) -> None:
        model = retrying(_Base)(times=99)
        with patience(LONG):
            self._give_up(model)
        self.assertGreater(self.clock, 300)
        self.assertLessEqual(self.clock, 600)

    def test_a_call_nobody_set_a_patience_for_stops_within_its_limit(self) -> None:
        self._give_up(retrying(_Base)(times=99))
        self.assertLessEqual(self.clock, 90)
        with mock.patch.dict(os.environ, {"VERTEX_RETRY_BUDGET_SEC": "10"}):
            self.clock = 0.0
            self._give_up(retrying(_Base)(times=99))
            self.assertLessEqual(self.clock, 10)
        with mock.patch.dict(os.environ, {"VERTEX_MAX_RETRIES": "0"}):
            self._give_up(retrying(_Base)(times=99))
            self.assertEqual(self.waits, [])

    def test_a_patience_ends_with_its_block(self) -> None:
        with patience(NONE):
            pass
        self.assertEqual(self.run_all(_astream, retrying(_Base)(times=1)), ["a", "b"])

    def test_waits_grow_unless_the_provider_named_one(self) -> None:
        busy = Trouble(Kind.BUSY)
        self.assertEqual([wait_before(i, busy) for i in range(7)], [*LADDER, LADDER[-1]])
        self.assertEqual(wait_before(0, Trouble(Kind.BUSY, retry_after=12.5)), 12.5)
        self.assertEqual(wait_before(3, Trouble(Kind.BUSY, retry_after=0.0)), 1.0)


class WhoIsTold(_Retrying):
    def _listen(self, callback: Any) -> Callable[[], None]:
        remove = add_wait_listener(callback)
        self.addCleanup(remove)
        return remove

    def test_every_wait_is_announced_before_it_starts(self) -> None:
        heard: list[Waiting] = []
        self._listen(heard.append)
        self.run_all(_astream, retrying(_Base)(times=2))
        self.assertEqual([w.attempt for w in heard], [1, 2])
        self.assertEqual([w.delay for w in heard], self.waits)
        self.assertEqual(heard[0].trouble.kind, Kind.BUSY)
        self.assertRegex(heard[1].line(), r"^fake-gemini is busy · trying again in \ds$")

    def test_nothing_is_said_when_nothing_is_wrong(self) -> None:
        heard: list[Waiting] = []
        self._listen(heard.append)
        self.run_all(_astream, retrying(_Base)())
        self.assertEqual(heard, [])

    def test_a_broken_listener_breaks_neither_the_call_nor_the_others(self) -> None:
        heard: list[Waiting] = []
        self._listen(mock.Mock(side_effect=RuntimeError("listener bug")))
        self._listen(heard.append)
        self.assertEqual(self.run_all(_astream, retrying(_Base)(times=1)), ["a", "b"])
        self.assertEqual(len(heard), 1)

    def test_removing_a_listener_leaves_the_others(self) -> None:
        first: list[Waiting] = []
        second: list[Waiting] = []
        remove = self._listen(first.append)
        self._listen(second.append)
        remove()
        self.run_all(_astream, retrying(_Base)(times=1))
        self.assertEqual((len(first), len(second)), (0, 1))


class OneClassPerBase(unittest.TestCase):
    def test_the_class_is_cached(self) -> None:
        self.assertIs(retrying(_Base), retrying(_Base))
        self.assertTrue(issubclass(retrying(_Base), _Base))


if __name__ == "__main__":
    unittest.main()
