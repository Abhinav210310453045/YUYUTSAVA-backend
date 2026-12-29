"""The terminal's prompt for a model that didn't answer.

The model's side is a real ``Desk``; the user's is a script of typed lines. The real
line reader is driven through a pipe, because giving the terminal back at once is the
reason it exists.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import re
import time
import unittest
from typing import Any
from unittest import mock

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from yuyutsava.cli import model_prompt
from yuyutsava.cli.line_reader import read_line_or_leave
from yuyutsava.cli.model_prompt import ModelPrompt, waiting_line
from yuyutsava.core.streaming import StreamEvent
from yuyutsava.llm.desk import Answer, Case, Desk, Do, State
from yuyutsava.llm.failures import Words
from yuyutsava.llm.suggest import Suggestion
from yuyutsava.llm.trouble import Kind, Trouble

FLASH = Suggestion("vertex/flash", "Gemini 3.5 Flash", "worked 4 minutes ago")
QWEN = Suggestion("ollama/qwen", "Qwen", "not tried yet · runs on this computer")
_CODES = re.compile(r"\x1b\[[0-9;]*m")


class _Renderer:
    """What the prompt asks of a renderer, and what it was shown."""

    def __init__(self) -> None:
        self.rendered: list[str] = []
        self.waiting: Any = None
        self.paused = False

    async def render(self, event: StreamEvent) -> None:
        self.rendered.append(event.kind)

    def note_waiting(self, waiting: Any) -> None:
        self.waiting = waiting

    @contextlib.contextmanager
    def pause(self):
        self.paused = True
        try:
            yield
        finally:
            self.paused = False


class _Prompting(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.desk = Desk()
        self.renderer = _Renderer()
        self.typed: asyncio.Queue[str | None] = asyncio.Queue()
        self.prompt = ModelPrompt("t", renderer=self.renderer, read=self.read)
        seat = self.enterContext(self.desk.attended("t", self.prompt.show))
        self.case = seat.case = Case(seat.tell)
        self.case.words = Words("Gemini 4 Hydrogen is busy", "Your message is safe.")
        self.case.trouble = Trouble(Kind.BUSY)
        self.case.model = ("vertex/hydrogen", "Gemini 4 Hydrogen")
        self.case.suggestions = [FLASH, QWEN]
        self.case.next_try = time.time() + 8
        self.enterContext(mock.patch.object(model_prompt, "model_desk", lambda: self.desk))
        self.screen = io.StringIO()
        self.enterContext(contextlib.redirect_stderr(self.screen))
        self.addAsyncCleanup(self.prompt.close)

    async def read(self, _prompt: str, _status: Any) -> str | None:
        return await self.typed.get()

    async def type(self, line: str | None) -> None:
        self.typed.put_nowait(line)
        await asyncio.sleep(0.01)

    async def said(self) -> Answer:
        return await asyncio.wait_for(self.case.next_answer(), 1)

    def shown(self) -> str:
        text = _CODES.sub("", self.screen.getvalue())
        self.screen.seek(0)
        self.screen.truncate()
        return text


class TheList(_Prompting):
    async def test_says_what_happened_and_numbers_what_can_be_done(self) -> None:
        await self.case.show()
        self.assertEqual(
            [line for line in self.shown().splitlines() if line],
            [
                "  ⚠ Gemini 4 Hydrogen is busy",
                "    Your message is safe.",
                "    1  Continue with Gemini 3.5 Flash   worked 4 minutes ago",
                "    2  Keep trying",
                "    3  Other models",
                "    4  Stop",
            ],
        )

    async def test_puts_waiting_after_another_model_when_it_cannot_help(self) -> None:
        self.case.trouble = Trouble(Kind.REFUSED)
        await self.case.show()
        numbered = re.findall(r"\d  (.+?)(?:   |\n)", self.shown())
        self.assertEqual(
            numbered, ["Continue with Gemini 3.5 Flash", "Other models", "Try again", "Stop"]
        )

    async def test_is_printed_once_for_one_trouble(self) -> None:
        await self.case.show()
        self.shown()
        self.case.tries, self.case.trying = 3, True
        await self.case.show()
        self.assertEqual(self.shown(), "")

    async def test_is_printed_again_when_something_else_goes_wrong(self) -> None:
        await self.case.show()
        self.shown()
        self.case.words = Words("Your account can't use Gemini 3.5 Flash", "Try another.")
        await self.case.show()
        self.assertIn("Your account can't use Gemini 3.5 Flash", self.shown())


class TheAnswer(_Prompting):
    async def test_a_number_is_what_it_said_on_screen(self) -> None:
        await self.case.show()
        for typed, answer in (("1", Answer(Do.USE, "vertex/flash")), ("2", Answer(Do.KEEP))):
            await self.type(typed)
            self.assertEqual(await self.said(), answer)
        await self.type("4")
        self.assertEqual(await self.said(), Answer(Do.STOP))

    async def test_other_models_are_listed_with_their_own_numbers(self) -> None:
        await self.case.show()
        self.shown()
        await self.type("3")
        self.assertIn("2  Qwen   not tried yet · runs on this computer", self.shown())
        await self.type("2")
        self.assertEqual(await self.said(), Answer(Do.USE, "ollama/qwen"))

    async def test_other_models_asked_for_early_are_listed_when_found(self) -> None:
        self.case.suggestions, self.case.searching = [], True
        await self.case.show()
        self.shown()
        await self.type("2")
        self.assertIn("Looking for other models", self.shown())
        self.case.suggestions, self.case.searching = [FLASH], False
        await self.case.show()
        self.assertIn("1  Gemini 3.5 Flash", self.shown())
        await self.type("1")
        self.assertEqual(await self.said(), Answer(Do.USE, "vertex/flash"))

    async def test_anything_else_typed_is_not_an_answer(self) -> None:
        await self.case.show()
        for typed in ("", "yes", "0", "5"):
            await self.type(typed)
        self.assertEqual(self.shown().count("Type a number from 1 to 4."), 3)
        await self.type("2")
        self.assertEqual(await self.said(), Answer(Do.KEEP))

    async def test_ctrl_c_stops(self) -> None:
        await self.case.show()
        await self.type(None)
        self.assertEqual(await self.said(), Answer(Do.STOP))

    async def test_still_open_after_choosing_to_keep_trying(self) -> None:
        await self.case.show()
        await self.type("2")
        self.case.state = State.TRYING
        await self.case.show()
        await self.type("1")
        await self.said()
        self.assertEqual(await self.said(), Answer(Do.USE, "vertex/flash"))


class WhenItIsOver(_Prompting):
    async def test_the_terminal_goes_back_to_the_reply(self) -> None:
        await self.case.show()
        await asyncio.sleep(0)
        self.assertTrue(self.renderer.paused)
        self.shown()
        await self.case.close("answered")
        self.assertFalse(self.renderer.paused)
        self.assertEqual(self.shown(), "")

    async def test_a_new_model_is_named(self) -> None:
        await self.case.show()
        self.shown()
        self.case.model = ("vertex/flash", "Gemini 3.5 Flash")
        await self.case.close("switched")
        self.assertIn("✓ Continuing with Gemini 3.5 Flash.", self.shown())


class TheRestOfTheTurn(_Prompting):
    async def test_goes_to_the_renderer(self) -> None:
        await self.prompt.on_event(StreamEvent("token", {"text": "hi"}))
        await self.prompt.on_event(StreamEvent("model_trouble", self.case.wire()))
        self.assertEqual(self.renderer.rendered, ["token"])


class TheStatus(_Prompting):
    async def test_counts_down(self) -> None:
        await self.case.show()
        now = time.time()
        with mock.patch.object(model_prompt.time, "time", lambda: now + 5):
            self.assertEqual(self.renderer.waiting.line(), "Trying Gemini 4 Hydrogen again in 3s")

    def test_says_what_is_happening(self) -> None:
        self.case.tries = 2
        self.assertRegex(waiting_line(self.case.wire()), r"again in [78]s · try 3$")
        self.case.next_try = None
        self.assertEqual(
            waiting_line(self.case.wire()),
            "Tried 2 more times, with the same result · Waiting for your choice",
        )
        self.case.tries = 0
        self.assertEqual(waiting_line(self.case.wire()), "Waiting for your choice")
        self.case.trying = True
        self.assertEqual(waiting_line(self.case.wire()), "Trying Gemini 4 Hydrogen…")


class ReadingALine(unittest.IsolatedAsyncioTestCase):
    async def test_a_line_and_leaving_without_one(self) -> None:
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            pipe.send_text(" 2 \r")
            read = read_line_or_leave("> ", lambda: "8s")
            self.assertEqual(await asyncio.wait_for(read, 5), "2")

            waiting = asyncio.create_task(read_line_or_leave("> ", lambda: "8s"))
            await asyncio.sleep(0.05)
            waiting.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(waiting, 1)

            pipe.send_text("\x03")
            read = read_line_or_leave("> ", lambda: "8s")
            self.assertIsNone(await asyncio.wait_for(read, 5))


if __name__ == "__main__":
    unittest.main()
