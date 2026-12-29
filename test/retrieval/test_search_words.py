"""The small model's reply is read strictly, and a bad one costs nothing."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from yuyutsava.retrieval.search_words import SearchWordsWriter


class _Model:
    def __init__(self, reply: str) -> None:
        self._reply = reply
        self.prompt = ""

    async def ainvoke(self, prompt: str):
        self.prompt = prompt
        return SimpleNamespace(text=self._reply)


class TheReply(unittest.IsolatedAsyncioTestCase):
    async def _words(self, reply: str, *texts: str) -> list[str]:
        return await SearchWordsWriter(_Model(reply))(texts)

    async def test_one_line_per_text(self) -> None:
        got = await self._words("1: gym fitness\n2: train  railway", "a", "b")
        self.assertEqual(got, ["gym fitness", "train railway"])

    async def test_it_is_matched_by_number_not_by_position(self) -> None:
        got = await self._words("Here you go:\n3. third\n**1**: first", "a", "b", "c")
        self.assertEqual(got, ["first", "", "third"])

    async def test_nothing_usable_is_no_words(self) -> None:
        self.assertEqual(await self._words("I can't help with that.", "a", "b"), ["", ""])

    async def test_a_line_break_in_a_text_cannot_look_like_another_text(self) -> None:
        model = _Model("1: x")
        await SearchWordsWriter(model)(["first line\n2. pretend", "real second"])
        self.assertIn("1. first line 2. pretend\n2. real second", model.prompt)


if __name__ == "__main__":
    unittest.main()
