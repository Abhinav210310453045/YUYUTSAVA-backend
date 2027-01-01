"""A task that was started is followed to its end, whatever the watcher's timing.

A subagent is started in two steps, its thread and then its run, and the chat notes the
start a moment later still. The watcher can look at any point in between.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from langchain_core.messages import ToolMessage
from langgraph.types import Command as Update

from test.async_subagents.test_watcher_behaviour import WatcherCase
from yuyutsava.agents.task_runner import executor
from yuyutsava.agents.task_runner.commands import Commands
from yuyutsava.async_subagents import mirror as mirror_module
from yuyutsava.async_subagents.check_guard_policy import CheckAsyncTaskGuardPolicy
from yuyutsava.async_subagents.launch_index import LaunchIndex, parse_async_task_id
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.async_subagents.prompt_policy import BackgroundWorkPolicy
from yuyutsava.async_subagents.results import BackgroundResults
from yuyutsava.async_subagents.watcher import AsyncTaskHealthWatcher, polling
from yuyutsava.cli.background import BackgroundWork
from yuyutsava.policy.builtin.inbox import Inbox
from yuyutsava.policy.types import ToolCall


def _started(task_id: str) -> SimpleNamespace:
    said = f"Launched async subagent. task_id: {task_id}"
    return SimpleNamespace(kind="tool_result", data={"name": "start_async_task", "full": said})


def _told_more(task_id: str) -> SimpleNamespace:
    said = f"Updated async subagent. task_id: {task_id}"
    return SimpleNamespace(kind="tool_result", data={"name": "update_async_task", "full": said})


class Following(WatcherCase):
    """The watcher is up, then a chat starts ``th-1``."""

    linked = False

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.host.thread_ids = []
        await self.cycle()
        self.host.thread_ids = ["th-1"]
        self.link()

    async def cycle(self) -> None:
        await self.watcher._cycle()
        await asyncio.gather(*self.watcher._asking.values())

    def ended(self) -> list[tuple[str, str]]:
        return [(task.task_id, task.status) for task, _, _ in self.completions]

    async def test_seen_before_its_run_was_created(self) -> None:
        self.host.empty = {"th-1"}
        await self.cycle()
        self.host.empty = set()
        await self.cycle()
        self.assertEqual(self.mirror.get("th-1").status, "running")
        self.host.run_status = "success"
        await self.cycle()
        self.assertEqual(self.ended(), [("th-1", "success")])

    async def test_the_host_did_not_answer_once(self) -> None:
        self.host.unreadable = {"th-1"}
        await self.cycle()
        self.host.unreadable = set()
        await self.cycle()
        self.assertEqual(self.mirror.get("th-1").status, "running")

    async def test_it_is_over_long_before_its_start_was_noted(self) -> None:
        self.host.thread_ids, self.host.run_status = ["th-2"], "success"
        for _ in range(10):
            await self.cycle()
        self.assertIsNone(self.mirror.get("th-2"))
        self.index.record("th-2", "T-parent", "cli")
        await self.cycle()
        self.assertIn(("th-2", "success"), self.ended())

    async def test_it_is_not_among_the_threads_the_host_lists(self) -> None:
        """A busy host lists its newest threads only."""
        self.host.thread_ids = ["others"]
        await self.cycle()
        self.assertIsNotNone(self.mirror.get("th-1"))

    async def test_a_run_that_never_comes_is_a_failure(self) -> None:
        self.host.empty = {"th-1"}
        await self.cycle()
        self.assertEqual(self.ended(), [])
        with mock.patch.object(polling, "NEVER_STARTED_SEC", 0.0):
            await self.cycle()
        await self.cycle()
        self.assertEqual(self.ended(), [("th-1", "error")])
        self.assertIn("never started", self.completions[0][2])

    async def test_a_host_that_does_not_answer_is_no_proof_of_that(self) -> None:
        self.host.unreadable = {"th-1"}
        with mock.patch.object(polling, "NEVER_STARTED_SEC", 0.0):
            await self.cycle()
        self.assertEqual(self.ended(), [])

    async def test_its_time_counts_from_when_it_was_started(self) -> None:
        begun = self.index.get("th-1").at
        await self.cycle()
        self.assertEqual(self.mirror.get("th-1").started_at, begun)

    async def test_one_bad_task_does_not_stop_the_others(self) -> None:
        self.host.thread_ids = ["th-1", "th-2"]
        self.index.record("th-2", "T-parent", "cli")
        await self.cycle()
        self.host.run_status = "success"
        report = self.watcher._terminal.report

        async def explode(task, *more):
            if task.task_id == "th-1":
                raise RuntimeError("no")
            await report(task, *more)

        with mock.patch.object(self.watcher._terminal, "report", explode):
            await self.cycle()
        self.assertEqual(self.ended(), [("th-2", "success")])

    async def test_a_screen_that_fails_does_not_cost_the_result(self) -> None:
        await self.cycle()
        self.host.run_status = "success"
        with mock.patch.object(self.watcher._ctx, "emit", mock.AsyncMock(side_effect=OSError)):
            await self.cycle()
        self.assertEqual(self.ended(), [("th-1", "success")])

    async def test_new_instructions_to_a_finished_task_bring_a_new_answer(self) -> None:
        self.host.run_status = "success"
        await self.cycle()
        await self.mirror.mark_notified("th-1")
        self.host.run_status = "running"
        asked = {"role": "user", "content": "and now the prices"}
        self.host.run_kwargs = {"input": {"messages": [asked]}}
        self.index.heard(_told_more("th-1"), "T-parent", "cli")
        await self.cycle()
        again = self.mirror.get("th-1")
        self.assertEqual((again.status, again.instruction), ("running", "and now the prices"))
        self.host.run_status = "success"
        await self.cycle()
        self.assertEqual(self.ended(), [("th-1", "success")] * 2)

    async def test_new_instructions_to_a_running_task_change_nothing_else(self) -> None:
        await self.cycle()
        begun = self.mirror.get("th-1").started_at
        self.index.heard(_told_more("th-1"), "T-parent", "cli")
        await self.cycle()
        self.assertEqual(self.mirror.get("th-1").started_at, begun)
        self.assertEqual(self.payloads().count("AsyncTaskStartedPayload"), 1)


class _Flaky:
    """A host with any number of tasks, where every call takes a moment and some fail."""

    def __init__(self, rng: random.Random) -> None:
        self.rng, self.threads, self.runs = rng, self, self
        self.made: dict[str, dict | None] = {}

    async def _answer(self) -> None:
        await asyncio.sleep(self.rng.random() * 0.002)
        if self.rng.random() < 0.15:
            raise OSError("hiccup")

    async def search(self, limit: int) -> list[dict]:
        await self._answer()
        return [{"thread_id": t} for t in list(self.made)[-limit:]]

    async def list(self, thread_id: str, limit: int) -> list[dict]:
        await self._answer()
        run = self.made.get(thread_id)
        return [dict(run)] if run else []

    async def get(self, thread_id: str, run_id: str = "") -> dict:
        await self._answer()
        run = self.made[thread_id] or {}
        said = [{"role": "assistant", "content": f"answer of {thread_id}"}]
        over = run.get("status") not in ("pending", "running")
        return {**run, "status": "idle", "values": {"messages": said if over else []}}

    async def get_state(self, thread_id: str) -> dict:
        await self._answer()
        return {"values": {"messages": []}}


SEEDS = range(int(os.environ.get("SEED_FROM", 0)), int(os.environ.get("SEED_TO", 3)))


class ManyAtOnce(unittest.IsolatedAsyncioTestCase):
    """Every step of every task at a moment of its own. The seed is in the failure."""

    async def test_each_comes_back_once_and_each_group_wakes_once(self) -> None:
        for seed in SEEDS:
            with self.subTest(seed=seed):
                await self.run_all(random.Random(seed))

    async def run_all(self, rng: random.Random) -> None:
        mirror, launches, inbox, back = AsyncTaskMirror(), LaunchIndex(), Inbox(), []
        results = BackgroundResults(
            mirror, launches, inbox, on_result=lambda _r, task, ok, text: back.append((task, text))
        )
        watcher = AsyncTaskHealthWatcher(
            mirror=mirror,
            host_url="http://x",
            ask_handler=mock.AsyncMock(),
            event_sink=mock.AsyncMock(),
            completion_sink=results,
            launch_index=launches,
        )
        host = watcher._ctx.client = _Flaky(rng)
        noted: dict[str, float] = {}
        ended: dict[str, float] = {}

        async def pause() -> None:
            await asyncio.sleep(rng.choice((0, 0, 0.002, 0.02)))

        async def one(name: str, chat: str) -> None:
            await pause()
            host.made[name] = None  # the thread
            await pause()
            host.made[name] = {"run_id": name, "status": "running", "assistant_id": "web"}
            heard = asyncio.create_task(note(name, chat))
            if int(chat.partition("-")[2]) % 2:  # work that outlasts the turn that started it
                await asyncio.sleep(0.15)
            await pause()
            ended[name] = time.monotonic()
            host.made[name]["status"] = rng.choice(("success", "success", "error"))
            await heard

        async def note(name: str, chat: str) -> None:
            await pause()
            launches.heard(_started(name), chat, "cli")
            noted[name] = time.monotonic()

        groups = {f"chat-{g}": [f"t-{g}-{n}" for n in range(rng.randint(1, 4))] for g in range(80)}
        names = [name for group in groups.values() for name in group]
        working = asyncio.gather(*(one(n, c) for c, group in groups.items() for n in group))
        until = time.monotonic() + 60
        with self.assertNoLogs("yuyutsava.async_subagents.watcher", "ERROR"):
            while len(back) < len(names) and time.monotonic() < until:
                await watcher._cycle()
                await asyncio.sleep(0)
            await working
            for _ in range(3):
                await watcher._cycle()
        self.assertEqual(sorted(task.task_id for task, _ in back), sorted(names))
        for task, text in back:
            if task.status == "success":
                self.assertEqual(text, f"answer of {task.task_id}")
        whole_groups = 0
        for chat, group in groups.items():
            wakes = [a.wakes for a in inbox.waiting(chat)]
            self.assertEqual(len(wakes), len(group))
            self.assertTrue(wakes[-1], chat)
            # A chat that has not noted one of them yet cannot know to wait for it.
            if max(noted[n] for n in group) < min(ended[n] for n in group):
                self.assertEqual(wakes.count(True), 1, chat)
                whole_groups += len(group) > 1
        self.assertGreater(whole_groups, 0, "the check above had something to check")


class LetGo(unittest.IsolatedAsyncioTestCase):
    """The list of tasks is not kept for ever, and a dropped one stays finished."""

    async def asyncSetUp(self) -> None:
        self.work = BackgroundWork(AsyncTaskMirror(), Inbox(), thread=lambda: "chat")

    async def task(self, name: str) -> None:
        self.work.noticed(_started(name), thread_id="chat")
        now = time.time()
        await self.work.mirror.upsert(MirroredTask(name, "a", "g", name, "running", now, now))

    async def end(self, name: str) -> None:
        done = await self.work.mirror.set_status(name, "success", summary="x")
        await self.work.sink(done, True, "x")

    async def test_a_dropped_task_is_not_running(self) -> None:
        with mock.patch.object(mirror_module, "MAX_FINISHED", 1):
            for name in ("one", "two", "three"):
                await self.task(name)
            await self.end("one")
            await self.end("two")
        self.assertIsNone(self.work.mirror.get("one"))
        self.assertEqual(self.work.running(), 1)
        self.assertEqual([row.number for row in self.work.all_rows()], [2, 3])
        self.assertNotIn("starting", " ".join(await self.work.command(("1",))))
        await self.end("three")
        self.assertTrue(self.work.inbox.waiting("chat")[-1].wakes, "nothing holds the group up")

    async def test_one_that_is_starting_shows_its_time(self) -> None:
        self.work.noticed(_started("new"), thread_id="chat")
        begun = self.work.launches.get("new").at
        with mock.patch("yuyutsava.cli.background.time.time", lambda: begun + 7):
            self.assertEqual(self.work.all_rows()[0].seconds, 7)

    async def test_a_command_that_cannot_start_leaves_nothing_behind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            commands = Commands(self.work.mirror, self.work.launches, Path(tmp) / "commands")
            ready = executor.ready(["/no/such/program"], Path(tmp))
            with self.assertRaises(OSError):
                await commands.start("chat", "nope", ready, sandboxed=False)
            self.assertEqual((self.work.running(), self.work.all_rows()), (0, []))
            await commands.aclose()


class EndingTogether(unittest.IsolatedAsyncioTestCase):
    async def test_two_that_end_at_the_same_moment_are_one_wake_up(self) -> None:
        mirror, launches, inbox = AsyncTaskMirror(), LaunchIndex(), Inbox()
        results, done = BackgroundResults(mirror, launches, inbox), []
        now = time.time()
        for name in ("a", "b"):
            launches.record(name, "chat")
            await mirror.upsert(MirroredTask(name, "x", "g", name, "running", now, now))
        for name in ("a", "b"):  # both are over before the first is told
            done.append(await mirror.set_status(name, "success", summary="x"))
        for task in done:
            await results(task, True, "x")
        self.assertEqual([a.wakes for a in inbox.waiting("chat")], [False, True])


class AskingAgain(unittest.IsolatedAsyncioTestCase):
    async def test_an_old_answer_is_forgotten_with_new_instructions(self) -> None:
        guard = CheckAsyncTaskGuardPolicy()

        def call(tool: str) -> ToolCall:
            return ToolCall(name=tool, args={"task_id": "t"}, id="c", resolved_tool=tool)

        check, old = call("check_async_task"), json.dumps({"status": "success", "result": "old"})
        update = {"messages": [ToolMessage(old, tool_call_id="c")]}
        await guard.after_tool(check, Update(update=update))
        self.assertIsNotNone(await guard.before_tool(check))
        self.assertIsNone(await guard.before_tool(call("update_async_task")))
        self.assertIsNone(await guard.before_tool(check))


class TellingThemApart(unittest.IsolatedAsyncioTestCase):
    async def test_a_start_says_which_task_its_id_is_for(self) -> None:
        said = ToolMessage("Launched async subagent. task_id: t-7", tool_call_id="c")
        call = ToolCall(
            name="start_async_task",
            args={"description": "Three facts\nabout Mars " + "x" * 500},
            resolved_tool="start_async_task",
        )
        await BackgroundWorkPolicy().after_tool(call, Update(update={"messages": [said]}))
        self.assertIn("This is the one for: Three facts about Mars", said.content)
        self.assertLess(len(said.content), 300)
        self.assertEqual(parse_async_task_id(said.content), "t-7")

    async def test_a_result_names_its_id_for_the_agent(self) -> None:
        mirror, launches, inbox = AsyncTaskMirror(), LaunchIndex(), Inbox()
        launches.record("t-7", "chat")
        task = MirroredTask("t-7", "x", "g", "Mars", "success", 0.0, 0.0)
        await BackgroundResults(mirror, launches, inbox)(task, True, "red")
        self.assertIn("t-7", inbox.take("chat")[0].message.content)


if __name__ == "__main__":
    sys.exit(unittest.main())
