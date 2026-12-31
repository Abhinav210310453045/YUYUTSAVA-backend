"""Commands in the background: started, followed, stopped, and never left behind."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import psutil

from yuyutsava.agents.task_runner import commands as subject
from yuyutsava.agents.task_runner import executor
from yuyutsava.agents.task_runner.commands import CannotStay, Command, Commands, Output, plain
from yuyutsava.async_subagents.launch_index import LaunchIndex
from yuyutsava.async_subagents.mirror import AsyncTaskMirror
from yuyutsava.async_subagents.results import BackgroundResults
from yuyutsava.platform.process import born
from yuyutsava.policy.builtin.inbox import Inbox


class WhatACommandWrote(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "deep" / "out.txt"

    def test_it_is_read_from_where_one_stopped(self) -> None:
        output = Output(self.path)
        output.add("één\n".encode())
        text, end, _ = output.read()
        output.add(b"two\n")
        self.assertEqual((text, output.read(end)[0]), ("één\n", "two\n"))
        output.close()
        output.add(b"after the end")  # a late thread must not fail

    def test_too_much_drops_the_oldest_and_says_so(self) -> None:
        output = Output(self.path, keep=1_000)
        self.addCleanup(output.close)
        for i in range(500):
            output.add(f"line {i}\n".encode())
        text, end, missing = output.read()
        self.assertTrue(missing)
        self.assertTrue(text.endswith("line 499\n"))
        self.assertLessEqual(self.path.stat().st_size, 1_000)
        self.assertEqual(output.read(end), ("", end, False))

    def test_colours_go_and_a_redrawn_line_is_its_last_version(self) -> None:
        self.assertEqual(plain(b"\x1b[31mred\x1b[0m\r\n10%\r50%\r100%\nend"), "red\n100%\nend")

    def test_the_last_line_is_what_it_is_doing(self) -> None:
        output = Output(self.path)
        self.addCleanup(output.close)
        self.assertEqual(output.last_line(), "")
        output.add(b"building\n   compiling 214 modules  \n\n")
        self.assertEqual(output.last_line(), "compiling 214 modules")


class InTheBackground(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.mirror, self.launches, self.inbox = AsyncTaskMirror(), LaunchIndex(), Inbox()
        self.commands = Commands(self.mirror, self.launches, self.folder / "commands")
        results = BackgroundResults(self.mirror, self.launches, self.inbox)

        async def ended(command: Command, task: object) -> None:
            await results.command_ended(task, command.exit_code, command.tail())

        self.commands.on_end = ended
        self.launches.begin_turn("chat")

    async def asyncTearDown(self) -> None:
        await self.commands.aclose()

    async def start(self, code: str, **more: object) -> Command:
        ready = executor.ready([sys.executable, "-c", code], self.folder)
        return await self.commands.start("chat", code, ready, sandboxed=False, **more)

    async def over(self, *commands: Command) -> None:
        for command in commands:
            await asyncio.wait_for(command.over.wait(), 30)
        await asyncio.sleep(0.05)

    async def test_a_group_wakes_the_agent_once_and_the_server_holds_nobody_up(self) -> None:
        server = await self.start("import time; print('ready'); time.sleep(60)", lasting=True)
        quick = await self.start("print('quick')")
        slow = await self.start("import time; time.sleep(1); print('slow'); raise SystemExit(3)")
        self.assertEqual([c.number for c in (server, quick, slow)], [1, 2, 3])
        await self.over(quick)
        self.assertFalse(any(a.wakes for a in self.inbox.waiting("chat")))
        await self.over(slow)
        told = [a.message.content for a in self.inbox.waiting("chat")]
        self.assertTrue(self.inbox.waiting("chat")[-1].wakes)
        self.assertIn("Command 2 ended with exit code 0", told[0])
        self.assertIn("Still running, started together with it: task 3.", told[0])
        self.assertIn("exit code 3", told[1])
        self.assertIn("slow", told[1])
        self.assertEqual(server.state, "running")

    async def test_a_server_that_ends_by_itself_is_news_at_once(self) -> None:
        await self.start("import time; time.sleep(60)")
        server = await self.start("print('port 3000 is in use')", lasting=True)
        await self.over(server)
        (arrival,) = self.inbox.waiting("chat")
        self.assertTrue(arrival.wakes)
        self.assertIn("It was meant to keep running", arrival.message.content)
        self.assertIn("port 3000 is in use", arrival.message.content)

    async def test_one_that_was_stopped_is_no_news(self) -> None:
        command = await self.start("import time; time.sleep(60)")
        self.assertTrue(await self.commands.stop(command))
        self.assertFalse(await self.commands.stop(command))
        self.assertEqual(self.inbox.waiting("chat"), [])
        self.assertEqual(self.mirror.get(command.record.task_id).status, "cancelled")

    async def test_waiting_ends_with_the_text_or_the_end_or_the_time(self) -> None:
        command = await self.start(
            "import time; print('booting'); time.sleep(.5); print('ready on 1'); time.sleep(60)"
        )
        begun = time.monotonic()
        await self.commands.wait(command, 20, until="ready on 1")
        self.assertIn("ready on 1", command.output.read()[0])
        await self.commands.wait(command, 0.2, until="never")
        self.assertLess(time.monotonic() - begun, 15)

    async def test_its_own_limit_stops_it_and_is_said(self) -> None:
        command = await self.start("import time; time.sleep(60)", timeout=1.0)
        await self.over(command)
        self.assertIn("stopped after its limit of 1 seconds", command.tail())

    async def test_not_more_than_eight_and_never_a_command_that_is_not_there(self) -> None:
        with mock.patch.object(self.mirror, "count_running", return_value=8):
            with self.assertRaisesRegex(CannotStay, "8 things already run"):
                await self.start("pass")
        with self.assertRaises(OSError):
            await self.commands.start(
                "chat", "x", executor.ready(["no-such-program"], self.folder), sandboxed=False
            )
        self.assertEqual(self.mirror.list_all(), [])

    async def test_closing_the_chat_leaves_nothing(self) -> None:
        command = await self.start("import time; time.sleep(60)")
        pid = command.program.pid
        self.assertTrue(psutil.pid_exists(pid))
        await self.commands.aclose()
        self.assertFalse(psutil.pid_exists(pid))
        self.assertFalse((self.folder / "commands").exists())

    async def test_what_a_killed_chat_left_is_cleared_up_by_the_next(self) -> None:
        with mock.patch.dict(os.environ, {"YUYUTSAVA_HOME": str(self.folder)}):
            ours = await Commands.open(self.mirror, self.launches)
            sleeps = [sys.executable, "-c", "import time; time.sleep(60)"]
            command = await ours.start(
                "chat", "sleep", executor.ready(sleeps, self.folder), sandboxed=False
            )
            pid, folder = command.program.pid, command.output.path.parent
            other = await Commands.open(self.mirror, self.launches)
            await other.aclose()
            self.assertTrue(psutil.pid_exists(pid), "its chat is open")
            self.assertTrue(folder.exists())
            # As if the chat had been killed: the system lets go of its lock and files.
            command.output.close()
            ours._lock.release()
            next_one = await Commands.open(self.mirror, self.launches)
            await self.over(command)
            self.assertFalse(psutil.pid_exists(pid))
            self.assertFalse(folder.exists())
            await next_one.aclose()

    async def test_clearing_up_never_keeps_a_chat_from_opening(self) -> None:
        """On Windows a virus scanner can hold a file, and a note can be half written."""
        root = self.folder / "commands"
        for name, text in (("1-1", "not json"), ("no-number", '{"pid": 1}'), ("2", "[]")):
            (root / name).mkdir(parents=True)
            (root / name / "command-x.run").write_text(text)
        (root / "a file").write_text("")
        with mock.patch("shutil.os.unlink", side_effect=PermissionError("held")):
            subject.stop_orphans(root)
        subject.stop_orphans(root)
        self.assertEqual([p.name for p in root.iterdir()], ["a file"])
        subject.stop_orphans(self.folder / "not there")

    async def test_a_number_given_out_again_is_not_mistaken_for_it(self) -> None:
        """The note's process ended long ago, and its number is somebody else's now."""
        dead = self.folder / "commands" / "left"
        dead.mkdir(parents=True)
        mine = {"pid": os.getpid(), "mark": "x", "born": born(os.getpid()) - 9}
        (dead / "command-old.run").write_text(json.dumps(mine))
        await asyncio.to_thread(subject.stop_orphans, dead.parent)
        self.assertFalse(dead.exists())  # and we are still here


if __name__ == "__main__":
    unittest.main()
