"""What is known of each model: enough to suggest one, shared, and gone in a day."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from yuyutsava.llm import health
from yuyutsava.llm.health import ModelHealth
from yuyutsava.llm.trouble import Kind, Trouble

GEMINI = "vertex/gemini-3.5-flash"


class ModelHealthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "model_health.json"
        self.now = 1_000_000.0
        patched = mock.patch.object(health.time, "time", lambda: self.now)
        patched.start()
        self.addCleanup(patched.stop)
        self.health = ModelHealth(self.path)

    async def test_an_unknown_model_is_neither_good_nor_bad(self) -> None:
        self.assertFalse(self.health.of(GEMINI).ok)
        self.assertFalse(self.health.of(GEMINI).refused)

    async def test_the_latest_word_counts(self) -> None:
        await self.health.failed(GEMINI, Trouble(Kind.REFUSED))
        self.assertTrue(self.health.of(GEMINI).refused)
        self.now += 5
        await self.health.worked(GEMINI)
        self.assertTrue(self.health.of(GEMINI).ok)
        self.assertFalse(self.health.of(GEMINI).refused)

    async def test_busy_is_not_a_refusal(self) -> None:
        await self.health.failed(GEMINI, Trouble(Kind.BUSY))
        self.assertFalse(self.health.of(GEMINI).ok)
        self.assertFalse(self.health.of(GEMINI).refused)

    async def test_another_process_sees_it(self) -> None:
        await self.health.worked(GEMINI)
        self.assertTrue(ModelHealth(self.path).of(GEMINI).ok)

    async def test_two_processes_keep_each_others_models(self) -> None:
        other = ModelHealth(self.path)
        await self.health.worked(GEMINI)
        await other.worked("groq/llama")
        self.assertEqual(set(ModelHealth(self.path).all()), {GEMINI, "groq/llama"})

    async def test_a_model_in_steady_use_is_not_written_on_every_call(self) -> None:
        with mock.patch.object(health, "replace_text", wraps=health.replace_text) as write:
            for _ in range(5):
                await self.health.worked(GEMINI)
                self.now += 1
            self.assertEqual(write.call_count, 1)
            self.now += 60
            await self.health.worked(GEMINI)
            self.assertEqual(write.call_count, 2)

    async def test_yesterday_says_nothing_about_now(self) -> None:
        await self.health.worked(GEMINI)
        self.now += 25 * 3600
        self.assertEqual(self.health.all(), {})
        await self.health.worked("groq/llama")
        self.assertEqual(list(json.loads(self.path.read_text())), ["groq/llama"])

    async def test_a_broken_file_is_no_worse_than_none(self) -> None:
        for text in ("", "[]", '{"a": 1}', '{"a": {"color": "red"}}'):
            with self.subTest(text):
                self.path.write_text(text)
                self.assertEqual(ModelHealth(self.path).all(), {})

    async def test_a_file_it_cannot_write_costs_nothing(self) -> None:
        with mock.patch.object(health, "replace_text", side_effect=OSError("full")):
            await self.health.worked(GEMINI)
        self.assertTrue(self.health.of(GEMINI).ok)


if __name__ == "__main__":
    unittest.main()
