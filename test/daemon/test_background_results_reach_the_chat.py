"""In the app too, a group of background tasks wakes its chat once, with whole replies."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from yuyutsava.agents.task_runner import executor
from yuyutsava.agents.task_runner.commands import Commands
from yuyutsava.async_subagents.launch_index import LaunchIndex
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.async_subagents.results import BackgroundResults
from yuyutsava.async_subagents.watcher import AsyncTaskHealthWatcher
from yuyutsava.core.async_host import BackgroundStores
from yuyutsava.core.streaming import StreamEvent
from yuyutsava.daemon import bootstrap
from yuyutsava.daemon.channels import ChannelRouter
from yuyutsava.daemon.orchestrator_loop import LoopServices, OrchestratorLoop
from yuyutsava.daemon.turn_registry import TurnRegistry
from yuyutsava.policy.builtin.inbox import Inbox
from yuyutsava.storage.task_registry import TaskRegistry
from yuyutsava.storage.task_store_unified import sqlite_task_store


class OneWakeUp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue: asyncio.Queue = asyncio.Queue()
        self.mirror, launches, self.inbox = AsyncTaskMirror(), LaunchIndex(), Inbox()
        self.sink = bootstrap._completion_sink(
            self.queue, launches, BackgroundResults(self.mirror, launches, self.inbox), self.inbox
        )
        self.turns = TurnRegistry()
        self.loop = OrchestratorLoop(
            task_queue=self.queue,
            channels=ChannelRouter(channels=[]),
            store=SimpleNamespace(),
            orchestrator_model=object(),
            deps=SimpleNamespace(skill_registry=None, async_task_mirror=None, memory_store=None),
            orchestrator_token_budget=1000,
            services=LoopServices(
                task_registry=TaskRegistry(sqlite_task_store(Path(tmp.name) / "state.db")),
                turns=self.turns,
                inbox=self.inbox,
            ),
        )
        self.messages: list = []
        now = time.time()
        for name in ("a", "b"):
            launches.record(name, "T-chat", "cli")
            await self.mirror.upsert(MirroredTask(name, "gp", "g", name, "running", now, now))
        self.fails = False

        async def stream(graph, message, **_kw):
            self.messages.append(message)
            if self.fails:
                raise RuntimeError("boom")
            yield StreamEvent(kind="final", data={"text": "Both are in."})

        for target, value in (
            ("build_orchestrator", mock.Mock(return_value=object())),
            ("astream_agent_iter", stream),
        ):
            patch = mock.patch(f"yuyutsava.daemon.orchestrator_loop.{target}", value)
            patch.start()
            self.addCleanup(patch.stop)

    async def finish(self, name: str) -> None:
        reply = f"{name}: " + "z" * 5_000
        await self.sink(await self.mirror.set_status(name, "success", summary=reply), True, reply)

    async def test_the_group_wakes_it_once_with_everything_whole(self) -> None:
        await self.finish("a")
        self.assertTrue(self.queue.empty(), "the other one is still running")
        await self.finish("b")
        await self.loop._run_task(self.queue.get_nowait())
        self.assertTrue(self.queue.empty())
        told = [m.content for m in self.messages[0]]
        self.assertEqual(len(told), 2)
        self.assertIn("a: " + "z" * 5_000, told[0])
        self.assertIn("b: " + "z" * 5_000, told[1])

    async def test_a_user_who_wrote_first_has_heard_it_already(self) -> None:
        await self.finish("a")
        await self.finish("b")
        self.inbox.take("T-chat")  # their own turn took it along
        await self.loop._run_task(self.queue.get_nowait())
        self.assertEqual(self.messages, [])
        self.assertEqual(list(self.turns.channel("T-chat").ring), [], "no empty reply")

    async def test_a_wake_up_that_fails_loses_nothing(self) -> None:
        await self.finish("a")
        await self.finish("b")
        self.fails = True
        with self.assertRaises(RuntimeError):
            await self.loop._run_task(self.queue.get_nowait())
        self.assertEqual(len(self.inbox.waiting("T-chat")), 2)


class ACommandInTheApp(unittest.IsolatedAsyncioTestCase):
    async def test_it_shows_in_tasks_and_wakes_its_chat_when_it_ends(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        queue: asyncio.Queue = asyncio.Queue()
        launches, inbox, channels = LaunchIndex(), Inbox(), mock.AsyncMock()
        with (
            mock.patch.dict("os.environ", {"YUYUTSAVA_HOME": tmp.name}),
            mock.patch.object(bootstrap, "acquire_or_attach_host") as attach,
            mock.patch.object(bootstrap, "register_host_cleanup"),
            mock.patch("yuyutsava.async_subagents.watcher.health.get_client"),
        ):
            attach.return_value = SimpleNamespace(url="http://h", host=None)
            subs = await bootstrap.build_async_subagents(
                bg_subagent_list=[],
                models=None,
                checkpointer=None,
                stores=BackgroundStores(),
                channels=channels,
                task_queue=queue,
                launch_index=launches,
                inbox=inbox,
            )
        self.addAsyncCleanup(subs.watcher.shutdown)
        ready = executor.ready([sys.executable, "-c", "print('built')"], Path(tmp.name))
        command = await subs.commands.start("T-chat", "make", ready, sandboxed=False)
        woken = await asyncio.wait_for(queue.get(), 30)
        self.assertEqual((woken.kind, woken.parent_thread_id), ("subagent_completed", "T-chat"))
        self.assertIn("built", inbox.take("T-chat")[0].message.content)
        (task,) = subs.watcher.tasks()
        self.assertEqual((task.instruction, task.status), ("$ make", "success"))
        ran, wrote = await subs.watcher.get_task_transcript(command.record.task_id)
        self.assertIn("make", ran["tool_args"])
        self.assertIn("built", wrote["text"])
        kinds = [call.args[0].payload.kind for call in channels.post_event.await_args_list]
        self.assertEqual((kinds[0], kinds[-1]), ("async_task_started", "async_task_completed"))

    async def test_stopping_the_last_of_a_group_wakes_the_chat_for_the_others(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        queue: asyncio.Queue = asyncio.Queue()
        launches, inbox = LaunchIndex(), Inbox()
        with (
            mock.patch.dict("os.environ", {"YUYUTSAVA_HOME": tmp.name}),
            mock.patch.object(bootstrap, "acquire_or_attach_host") as attach,
            mock.patch.object(bootstrap, "register_host_cleanup"),
            mock.patch("yuyutsava.async_subagents.watcher.health.get_client"),
        ):
            attach.return_value = SimpleNamespace(url="http://h", host=None)
            subs = await bootstrap.build_async_subagents(
                bg_subagent_list=[],
                models=None,
                checkpointer=None,
                stores=BackgroundStores(),
                channels=mock.AsyncMock(),
                task_queue=queue,
                launch_index=launches,
                inbox=inbox,
            )
        self.addAsyncCleanup(subs.watcher.shutdown)
        here = Path(tmp.name)
        sleeps = executor.ready([sys.executable, "-c", "import time; time.sleep(60)"], here)
        long = await subs.commands.start("T-chat", "sleep", sleeps, sandboxed=False)
        quick = executor.ready([sys.executable, "-c", "print('built')"], here)
        await subs.commands.start("T-chat", "make", quick, sandboxed=False)
        while not inbox.waiting("T-chat"):
            await asyncio.sleep(0.05)
        self.assertTrue(queue.empty(), "the other still runs")
        await subs.watcher.cancel_task(long.record.task_id)
        woken = await asyncio.wait_for(queue.get(), 10)
        self.assertEqual(woken.parent_thread_id, "T-chat")
        told = [arrival.message.content for arrival in inbox.take("T-chat")]
        self.assertIn("built", told[0])
        self.assertIn("The user stopped task 1", told[1])

    async def test_cancel_in_tasks_stops_the_program_itself(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        mirror, launches = AsyncTaskMirror(), LaunchIndex()
        commands = Commands(mirror, launches, Path(tmp.name))
        watcher = AsyncTaskHealthWatcher(
            mirror=mirror,
            host_url="http://h",
            ask_handler=mock.AsyncMock(),
            event_sink=mock.AsyncMock(),
            commands=commands,
        )
        sleeps = [sys.executable, "-c", "import time; time.sleep(60)"]
        command = await commands.start(
            "T-chat", "sleep", executor.ready(sleeps, Path(tmp.name)), sandboxed=False
        )
        self.assertEqual(await watcher.cancel_task(command.record.task_id), "cancelled")
        self.assertTrue(command.over.is_set())
        self.assertEqual(await watcher.cancel_task(command.record.task_id), "finished")
        await commands.aclose()


if __name__ == "__main__":
    unittest.main()
