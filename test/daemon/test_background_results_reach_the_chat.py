"""In the app too, a group of background tasks wakes its chat once, with whole replies."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from yuyutsava.async_subagents.launch_index import LaunchIndex
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.async_subagents.results import BackgroundResults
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
            launches.record(name, "T-chat", "cli", batch=1)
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


if __name__ == "__main__":
    unittest.main()
