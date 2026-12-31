"""`ReplLoop`: what the chat REPL does with each line it reads, and when it stops.

Commands go to the dispatcher, everything else is a turn, a finished turn
prints what it cost, and the loop ends on `/quit`, Ctrl+D or Ctrl+C at the
prompt. With background tasks it waits for more than a line, and reads on while a turn
runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import unittest
from types import SimpleNamespace
from typing import Any
from unittest import mock

from langchain_core.messages import HumanMessage

from yuyutsava.async_subagents.mirror import AsyncTaskMirror
from yuyutsava.cli.background import BackgroundWork
from yuyutsava.cli.commands import chat_repl as cr
from yuyutsava.policy.builtin.inbox import Arrival, Inbox


class _Commands:
    """Dispatcher stand-in: `/quit` quits, `/x` is handled, the rest is a message."""

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.session = SimpleNamespace(thread_id="thr-1")

    async def dispatch(self, text: str) -> cr.Outcome:
        self.seen.append(text)
        if text == "/quit":
            return cr.Outcome.QUIT
        if text == "/retry":
            return cr.Outcome.RETRY
        if text.startswith("/"):
            if text == "/new":
                self.session = SimpleNamespace(thread_id="thr-2")
            return cr.Outcome.HANDLED
        return cr.Outcome.NOT_A_COMMAND


def _reader(*lines: Any):
    """Yields each line; an exception instance is raised instead."""
    it = iter(lines)

    async def _read() -> str:
        item = next(it)
        if isinstance(item, BaseException):
            raise item
        return item

    return _read


class _EchoingRenderer:
    """Records what the loop asked it to attribute to the user."""

    def __init__(self) -> None:
        self.echoed: list[str] = []

    def user_message(self, text: str, *, when: str = "") -> None:
        self.echoed.append(text)


def _run(*lines: Any, turn_ok: bool = True, usage: str = "1 call", echo: bool = False) -> dict:
    commands = _Commands()
    renderer = _EchoingRenderer()
    turns: list[str] = []
    usage_calls: list[tuple] = []

    async def _one_turn(convo, text, **kw):
        turns.append("(retry)" if kw.get("retry") else text)
        return turn_ok

    async def _session_usage(store, thread_id, started):
        usage_calls.append((store, thread_id))
        return "ROWS"

    loop = cr.ReplLoop(
        commands=commands,
        convo="CONVO",
        renderer=renderer,
        ask_handler=None,
        dashboard=None,
        usage_store="USAGE",
        read_input=_reader(*lines),
        echo_input=echo,
    )
    err = io.StringIO()
    with (
        mock.patch.object(cr, "run_one_turn", _one_turn),
        mock.patch.object(cr, "session_usage", _session_usage),
        mock.patch.object(cr, "format_usage", lambda rows: usage),
        contextlib.redirect_stderr(err),
    ):
        asyncio.run(asyncio.wait_for(loop.run(), 10))
    return {
        "dispatched": commands.seen,
        "turns": turns,
        "usage_calls": usage_calls,
        "err": err.getvalue(),
        "echoed": renderer.echoed,
    }


class WhatEachLineDoes(unittest.TestCase):
    def test_commands_messages_and_blank_lines(self) -> None:
        out = _run("  hello  ", "", "   ", "/x", "again", "/quit", "never read")
        self.assertEqual(out["dispatched"], ["hello", "/x", "again", "/quit"])
        self.assertEqual(out["turns"], ["hello", "again"])

    def test_retry_runs_a_turn_that_sends_nothing(self) -> None:
        out = _run("hi", "/retry", "/quit")
        self.assertEqual(out["turns"], ["hi", "(retry)"])
        self.assertEqual(len(out["usage_calls"]), 2, "a retry's cost is printed too")

    def test_a_turn_prints_its_cost_for_the_current_session(self) -> None:
        out = _run("hi", "/new", "hi", "/quit")
        self.assertEqual(out["usage_calls"], [("USAGE", "thr-1"), ("USAGE", "thr-2")])
        self.assertEqual(out["err"].count("1 call"), 2)

    def test_a_failed_turn_prints_no_cost(self) -> None:
        out = _run("hi", "/quit", turn_ok=False)
        self.assertEqual(out["turns"], ["hi"])
        self.assertEqual(out["usage_calls"], [])

    def test_an_empty_cost_prints_nothing(self) -> None:
        out = _run("hi", "/quit", usage="")
        self.assertEqual(out["err"], "")


class TheUsersOwnMessagesReachTheTranscript(unittest.TestCase):
    """Nothing printed them before: in the split view prompt_toolkit erases the
    line on submit, so the transcript read as an unattributed monologue."""

    def test_every_line_the_loop_acts_on_is_attributed(self) -> None:
        out = _run("hello", "/x", "again", "/quit", echo=True)
        self.assertEqual(out["echoed"], ["hello", "/x", "again", "/quit"])

    def test_blank_lines_are_not_attributed(self) -> None:
        out = _run("", "   ", "hi", "/quit", echo=True)
        self.assertEqual(out["echoed"], ["hi", "/quit"])

    def test_a_terminal_that_echoes_for_us_is_not_double_printed(self) -> None:
        """The negative control. At a rich prompt on a TTY the line is already
        on screen, and printing it again would show it twice."""
        out = _run("hello", "/quit", echo=False)
        self.assertEqual(out["echoed"], [])


class WhenItStops(unittest.TestCase):
    def test_ctrl_d_and_ctrl_c_end_cleanly(self) -> None:
        for exc in (EOFError(), KeyboardInterrupt()):
            with self.subTest(exc=type(exc).__name__):
                out = _run("hi", exc, "never read")
                self.assertEqual(out["turns"], ["hi"])
                self.assertTrue(out["err"].endswith("\n"))


class _Typist:
    """A keyboard: `type` puts a line on it, whenever the test likes."""

    def __init__(self) -> None:
        self._lines: asyncio.Queue[Any] = asyncio.Queue()

    def type(self, line: Any) -> None:
        self._lines.put_nowait(line)

    async def read(self) -> str:
        line = await self._lines.get()
        if isinstance(line, BaseException):
            raise line
        return line


class WithBackgroundTasks(unittest.IsolatedAsyncioTestCase):
    """The user can always say something, and what tasks find comes back by itself."""

    async def asyncSetUp(self) -> None:
        self.keys, self.commands = _Typist(), _Commands()
        self.commands.tasks = mock.AsyncMock()
        self.commands.answered_a_pending_ask = mock.AsyncMock(return_value=False)
        self.renderer = mock.MagicMock()
        self.work = BackgroundWork(AsyncTaskMirror(), Inbox(), thread=lambda: "thr-1")
        self.turns: list[str] = []
        self.working = asyncio.Event()  # cleared: a turn goes on until it is set
        self.working.set()
        self.dashboard = mock.MagicMock()

    def start(self, *, dashboard: bool = True) -> asyncio.Task:
        async def one_turn(convo: Any, text: str, **_kw: Any) -> bool:
            heard = [a.message.content for a in self.work.inbox.take("thr-1")]
            self.turns.append(" + ".join([*heard, text]).strip(" +"))
            await self.working.wait()
            return False

        patch = mock.patch.object(cr, "run_one_turn", one_turn)
        patch.start()
        self.addCleanup(patch.stop)
        loop = cr.ReplLoop(
            commands=self.commands,
            convo=None,
            renderer=self.renderer,
            ask_handler=None,
            dashboard=self.dashboard if dashboard else None,
            usage_store=None,
            read_input=self.keys.read,
            background=self.work,
        )
        running = asyncio.create_task(loop.run())
        self.addCleanup(running.cancel)
        return running

    async def settle(self) -> None:
        for _ in range(20):
            await asyncio.sleep(0)

    def found(self, text: str, *, wakes: bool = True) -> None:
        self.work.inbox.put("thr-1", Arrival(HumanMessage(text, id=text), wakes=wakes))

    async def test_a_finished_group_starts_a_turn_by_itself(self) -> None:
        for dashboard in (True, False):
            with self.subTest(dashboard=dashboard):
                self.turns.clear()
                running = self.start(dashboard=dashboard)
                await self.settle()
                self.found("one of two", wakes=False)
                await self.settle()
                self.assertEqual(self.turns, [], "the other one is still running")
                self.found("the last")
                await self.settle()
                self.assertEqual(self.turns, ["one of two + the last"])
                running.cancel()

    async def test_what_is_typed_while_it_works_goes_to_the_agent(self) -> None:
        self.start()
        self.working.clear()
        self.keys.type("build it")
        await self.settle()
        self.keys.type("in blue")
        await self.settle()
        self.assertEqual(self.turns, ["build it"], "nothing was stopped, nothing started")
        waiting = self.work.inbox.waiting("thr-1")
        self.assertEqual([(a.message.content, a.said) for a in waiting], [("in blue", True)])
        self.working.set()  # the turn ends before it was read: it is answered next
        await self.settle()
        self.assertEqual(self.turns, ["build it", "in blue"])

    async def test_a_command_typed_meanwhile_waits_and_tasks_does_not(self) -> None:
        self.start()
        self.working.clear()
        self.keys.type("build it")
        await self.settle()
        self.keys.type("/tasks")
        self.keys.type("/x")
        self.keys.type("and then this")
        await self.settle()
        self.commands.tasks.assert_awaited_once()
        self.assertEqual(self.commands.seen, ["build it"])
        self.working.set()
        await self.settle()
        self.assertEqual(self.commands.seen, ["build it", "/x", "and then this"], "in order")

    async def test_leaving_asks_while_something_runs(self) -> None:
        self.work.running = lambda: 2
        asked: list[str] = []

        async def says(answer: str | None, prompt: str) -> str | None:
            asked.append(prompt)
            return answer

        running = self.start()
        with mock.patch.object(cr, "read_line", lambda p: says("n", p)):
            self.keys.type("/quit")
            await self.settle()
        self.assertFalse(running.done())
        self.assertIn("2 background tasks are still working", asked[0])
        with (
            mock.patch.object(cr, "read_line", lambda p: says(None, p)),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.keys.type(EOFError())
            await self.settle()
        self.assertTrue(running.done(), "leaving twice is leaving")


if __name__ == "__main__":
    unittest.main()
