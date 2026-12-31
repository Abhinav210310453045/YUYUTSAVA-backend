"""The background tasks of a terminal chat: the panel, the line, `/tasks`, and questions."""

from __future__ import annotations

import asyncio
import io
import re
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from rich.console import Console

from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.cli import background as subject
from yuyutsava.cli.background import BackgroundWork, TaskRow
from yuyutsava.cli.render.context_panel import panel_fragments
from yuyutsava.cli.render.renderer import RichChatRenderer
from yuyutsava.policy.builtin.inbox import Inbox
from yuyutsava.ports.channels import AsyncTaskProgressPayload, ChannelEvent


def _plain(lines: list[str]) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(lines))


class Work(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.work = BackgroundWork(AsyncTaskMirror(), Inbox(), thread=lambda: "chat")

    async def start(self, name: str, what: str, *, chat: str = "chat") -> None:
        said = {"name": "start_async_task", "full": f"Launched async subagent. task_id: {name}"}
        event = SimpleNamespace(kind="tool_result", data=said)
        self.work.noticed(event, thread_id=chat)
        now = time.time()
        await self.work.mirror.upsert(MirroredTask(name, "gp", "g", what, "running", now, now))

    async def finish(self, name: str, status: str = "success", reply: str = "found") -> None:
        done = await self.work.mirror.set_status(name, status, summary=reply, error=reply)
        await self.work.sink(done, status == "success", reply)

    async def test_rows_are_numbered_and_say_what_each_does(self) -> None:
        await self.start("t-1", "PolyHaven textures\nand more words")
        await self.start("t-2", "Iron Man models")
        await self.start("elsewhere", "another chat's", chat="other")
        await self.work.heard(
            ChannelEvent(AsyncTaskProgressPayload("t-2", "gp", "tool_call", "reading\n a page", 0))
        )
        await self.finish("t-1")
        rows = self.work.rows()
        self.assertEqual(
            [(r.number, r.what, r.state, r.doing) for r in rows],
            [
                (1, "PolyHaven textures", "done", ""),
                (2, "Iron Man models", "running", "reading a page"),
            ],
        )
        self.assertEqual(self.work.line(), "1 working in the background · 1 done · /tasks")
        self.assertEqual(self.work.running(), 1)

    async def test_a_finished_group_leaves_the_screen_after_a_while(self) -> None:
        await self.start("t-1", "one")
        await self.finish("t-1")
        self.assertEqual(len(self.work.rows()), 1)
        with mock.patch.object(subject, "_KEEP_SEC", -1.0):
            self.assertEqual(self.work.rows(), [])
            self.assertEqual(self.work.line(), "")
        self.assertEqual(len(self.work.all_rows()), 1, "/tasks still lists it")

    async def test_tasks_lists_shows_and_stops_by_number(self) -> None:
        await self.start("t-1", "one")
        await self.start("t-2", "two")
        await self.finish("t-1", reply="the whole answer\n" + "w" * 9_000)
        self.work.watcher = mock.AsyncMock()
        self.work.watcher.get_task_transcript.return_value = [
            {"role": "tool_call", "tool_name": "ws_search", "tool_args": '{"q": "x"}'},
            {"role": "tool_result", "tool_name": "ws_search", "text": "…"},
        ]
        listed = _plain(await self.work.command(()))
        self.assertRegex(listed, r"1  one  done, \d+s\n  2  two  running")
        self.assertNotIn("t-1", listed, "no ids")
        shown = _plain(await self.work.command(("1",)))
        self.assertIn('ws_search {"q": "x"}', shown)
        self.assertIn("w" * 9_000, shown)
        self.work.watcher.cancel_task.return_value = "cancelled"
        self.assertIn("Stopped task 2: two", _plain(await self.work.command(("stop", "2"))))
        self.work.watcher.cancel_task.assert_awaited_once_with("t-2")
        for wrong in (("9",), ("stop",), ("stop", "9"), ("x", "y", "z")):
            self.assertIn("usage", _plain(await self.work.command(wrong)))

    async def test_a_command_shows_its_last_lines_and_a_reply_all_of_them(self) -> None:
        row = TaskRow(4, "$ npm test", "done", 1.0, is_command=True)
        output = "exit code 0\n" + "\n".join(f"line {i}" for i in range(500))
        shown = subject._last_lines(output, row).splitlines()
        self.assertEqual(shown[:2], ["exit code 0", "… /tasks 4 shows more"])
        self.assertEqual((len(shown), shown[-1]), (22, "line 499"))
        self.assertEqual(subject._last_lines("exit code 0\nok", row), "exit code 0\nok")

    async def test_a_question_waits_for_the_prompt_and_names_its_task(self) -> None:
        await self.start("t-1", "delete old builds")
        asked: list = []

        async def answer(view) -> str:  # noqa: ANN001
            asked.append(view)
            return "approve"

        ask = SimpleNamespace(title="May I?", body="", options=["approve"], task_id="t-1")
        with mock.patch.object(subject, "prompt_for_ask", answer):
            waiting = asyncio.create_task(self.work.ask(ask))
            await asyncio.sleep(0)
            self.assertTrue(self.work.news.is_set())
            self.assertEqual(asked, [], "the prompt has the keyboard")
            await self.work.answer_questions()
            self.assertEqual(await waiting, "approve")
        self.assertEqual(asked[0].agent_path, "background task 1: delete old builds")

    async def test_closing_refuses_what_is_still_asked(self) -> None:
        ask = SimpleNamespace(title="", body="", options=[], task_id=None)
        waiting = asyncio.create_task(self.work.ask(ask))
        await asyncio.sleep(0)
        await self.work.aclose()
        self.assertEqual(await waiting, "reject")


class OnScreen(unittest.TestCase):
    ROWS = [
        TaskRow(1, "PolyHaven textures and quite a few more words", "running", 130, "searching"),
        TaskRow(2, "Iron Man models", "failed", 65, "no internet"),
        TaskRow(3, "Blender", "done", 5),
    ]

    def test_the_panel_lists_them_and_no_row_is_too_wide(self) -> None:
        for width in (34, 48):
            text = "".join(t for _s, t in panel_fragments(None, width=width, background=self.ROWS))
            lines = text.split("\n")
            self.assertTrue(any("BACKGROUND" in x and "1 of 3 running" in x for x in lines))
            self.assertTrue(any("1 PolyHaven" in x and "…" in x and "2m" in x for x in lines))
            self.assertTrue(any("no internet" in x for x in lines))
            self.assertLessEqual(max(map(len, lines)), width)
        self.assertNotIn("BACKGROUND", "".join(t for _s, t in panel_fragments(None, width=40)))

    def test_a_reply_is_shown_to_its_last_word(self) -> None:
        """It was cut at 4,000 characters, with a command to type for the rest."""
        out = io.StringIO()
        renderer = RichChatRenderer(
            verbose=False, workspace=None, console=Console(file=out, width=100), live=False
        )
        reply = "\n\n".join(f"Paragraph {i} of the report." for i in range(700))
        renderer.background_result(2, "the report", "done", reply)
        renderer._print_subagent_response(reply + "\n\nThe very end.")
        shown = out.getvalue()
        self.assertEqual(shown.count("Paragraph 699 of the report."), 2)
        self.assertIn("The very end.", shown)
        self.assertIn("task 2 done: the report", shown)
        self.assertNotIn("clipped", shown)


if __name__ == "__main__":
    unittest.main()
