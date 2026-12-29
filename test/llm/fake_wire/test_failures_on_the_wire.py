"""A failing provider, through its real SDK: read right, and asked again only as often as meant.

The SDKs retry on their own, wrap their errors and break mid-stream each in their own
way, so what a unit test with a hand-made error proves is not enough. Here a local
server refuses, and what is counted is the requests that reached it.

Run:  .venv/bin/python -m pytest test/llm/fake_wire
"""

from __future__ import annotations

import asyncio
import unittest
from typing import Any
from unittest import mock

from test.llm.fake_wire.servers import BREAK_OFF, Refusal
from test.llm.fake_wire.test_every_route import ROUTES, Wired
from yuyutsava.llm.factory import chat_model
from yuyutsava.llm.quirks import retrying as quirk
from yuyutsava.llm.quirks.retrying import NONE, QUICK, Patience, patience
from yuyutsava.llm.trouble import Kind, Trouble, read_trouble


def _google(status: int, name: str, said: str) -> Refusal:
    return Refusal(status, {"error": {"code": status, "status": name, "message": said}})


def _claude(status: int, name: str, said: str) -> Refusal:
    return Refusal(status, {"type": "error", "error": {"type": name, "message": said}})


def _openai(status: int, said: str) -> Refusal:
    return Refusal(status, {"error": {"message": said, "code": status}})


BUSY = {
    "vertex": _google(429, "RESOURCE_EXHAUSTED", "Resource exhausted."),
    "google": _google(503, "UNAVAILABLE", "The model is overloaded."),
    "anthropic": _claude(529, "overloaded_error", "Overloaded"),
    "openrouter": _openai(429, "Rate limited upstream"),
    "ollama": _openai(503, "server busy"),
}
REFUSED = {
    "vertex": _google(403, "PERMISSION_DENIED", "Needs paid billing."),
    "google": _google(403, "PERMISSION_DENIED", "Needs paid billing."),
    "anthropic": _claude(403, "permission_error", "Needs paid billing."),
    "openrouter": _openai(403, "Needs paid billing."),
    "ollama": _openai(403, "Needs paid billing."),
}


async def _no_sleep(_seconds: float) -> None:
    return None


class FailuresOnTheWire(Wired):
    def setUp(self) -> None:
        super().setUp()
        patched = mock.patch.object(quirk, "_asleep", _no_sleep)
        patched.start()
        self.addCleanup(patched.stop)

    def _fail(self, route: str, script: list[Any], how_long: Patience, streamed: bool) -> Trouble:
        """Call *route*, which must fail; what went wrong. Requests are in ``wire.seen``."""
        self.wire.seen.clear()
        self.wire.failures = {"/": list(script)}
        model = chat_model(self.target_of(ROUTES[route]))

        async def call() -> None:
            if streamed:
                async for _ in model.astream("go"):
                    pass
            else:
                await model.ainvoke("go")

        with patience(how_long), self.assertRaises(Exception) as caught:
            asyncio.run(call())
        trouble = read_trouble(caught.exception)
        self.assertIsNotNone(trouble, repr(caught.exception))
        return trouble

    def test_a_busy_provider_is_asked_as_often_as_meant_and_no_more(self) -> None:
        for route, answer in BUSY.items():
            for how_long, requests in ((NONE, 1), (QUICK, 2)):
                for streamed in (True, False):
                    with self.subTest(route=route, requests=requests, streamed=streamed):
                        trouble = self._fail(route, [answer] * 9, how_long, streamed)
                        self.assertEqual(trouble.kind, Kind.BUSY)
                        self.assertEqual(len(self.wire.seen), requests)

    def test_a_refusal_is_not_asked_again_and_keeps_its_words(self) -> None:
        for route, answer in REFUSED.items():
            for streamed in (True, False):
                with self.subTest(route=route, streamed=streamed):
                    trouble = self._fail(route, [answer] * 9, QUICK, streamed)
                    self.assertEqual(trouble, Trouble(Kind.REFUSED, 403, "Needs paid billing."))
                    self.assertEqual(len(self.wire.seen), 1)

    def test_an_answer_that_breaks_off_is_a_failure_and_not_a_short_answer(self) -> None:
        for route in ROUTES:
            with self.subTest(route=route):
                trouble = self._fail(route, [BREAK_OFF] * 9, QUICK, streamed=True)
                self.assertTrue(trouble.clears, trouble)
                # Words were already out, so it is the prompt's to ask again.
                self.assertEqual(len(self.wire.seen), 1)

    def test_a_server_that_is_not_running(self) -> None:
        self.wire.close()
        for route in ROUTES:
            for streamed in (True, False):
                with self.subTest(route=route, streamed=streamed):
                    trouble = self._fail(route, [], QUICK, streamed)
                    self.assertEqual(trouble, Trouble(Kind.OFFLINE))

    def test_a_wait_named_in_a_header_is_heard(self) -> None:
        busy = Refusal(429, {"error": {"message": "slow down"}}, {"retry-after": "7"})
        for route in ("anthropic", "openrouter", "ollama"):
            with self.subTest(route=route):
                self.assertEqual(self._fail(route, [busy] * 9, NONE, True).retry_after, 7.0)


if __name__ == "__main__":
    unittest.main()
