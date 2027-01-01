"""Background tasks as the app relies on them, now that they are on by default.

A person will have several of these going across several chats, so: one waiting
on an answer must not stop the others, each has to say which chat it belongs to
and what it was asked to do, and any of them can be stopped.
"""

from __future__ import annotations

import asyncio
import os
import unittest
from unittest import mock

from test.async_subagents.test_watcher_behaviour import WatcherCase
from yuyutsava.async_subagents.host import MAX_BACKGROUND_TASKS, AsyncSubagentHost
from yuyutsava.async_subagents.host_lock import HostAttachment
from yuyutsava.async_subagents.mirror import MAX_FINISHED, AsyncTaskMirror, MirroredTask
from yuyutsava.async_subagents.watcher.polling import LINK_ATTEMPTS
from yuyutsava.core import async_host
from yuyutsava.core.deps import MasterDeps
from yuyutsava.policy.builtin.inbox import Inbox


class SeveralTasks(WatcherCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.host.thread_ids = ["th-1", "th-2"]
        self.index.record("th-2", "T-other", "ui")

    async def test_a_waiting_question_does_not_stop_other_tasks(self) -> None:
        """It used to: the watcher awaited the answer inside its only loop."""
        answer = asyncio.Event()
        ask = self.watcher._ctx.ask

        async def slow_person(prompt):
            await answer.wait()
            return await ask(prompt)

        self.watcher._ctx.ask = slow_person
        await self.watcher._poller.discover_new_threads()
        self.host.per_thread["th-1"] = {
            "run_status": "success",
            "status": "interrupted",
            "interrupts": {"node": [{"id": "int-0", "value": {"question": "may I?"}}]},
        }
        await asyncio.wait_for(self.watcher._poll_known_tasks(), timeout=1)

        self.host.per_thread["th-2"] = {"run_status": "success", "status": "idle"}
        await asyncio.wait_for(self.watcher._poll_known_tasks(), timeout=1)
        self.assertEqual(self.mirror.get("th-2").status, "success", "the other task finished")
        await asyncio.sleep(0)  # the asking is a task of its own; let it start
        self.assertEqual(self.mirror.get("th-1").status, "awaiting_user")

        answer.set()
        await asyncio.gather(*self.watcher._asking.values())
        self.assertEqual(len(self.host.resumed), 1)
        self.assertEqual(self.watcher._asking, {})

    async def test_a_task_waiting_on_a_person_is_left_alone(self) -> None:
        release = asyncio.Event()

        async def slow_person(_prompt):
            await release.wait()
            return "approve"

        self.watcher._ctx.ask = slow_person
        await self.watcher._poller.discover_new_threads()
        self.host.interrupt_with({"question": "may I?"})
        await self.watcher._poll_known_tasks()
        asking = dict(self.watcher._asking)
        await self.watcher._poll_known_tasks()
        self.assertEqual(self.watcher._asking.keys(), asking.keys())
        self.assertEqual(self.watcher._asking["th-1"], asking["th-1"], "not asked twice")
        release.set()
        await asyncio.gather(*self.watcher._asking.values())

    async def test_the_list_comes_newest_first(self) -> None:
        for task_id, started in (("old", 1.0), ("new", 2.0)):
            await self.mirror.upsert(
                MirroredTask(
                    task_id=task_id,
                    agent_name="a",
                    graph_id="a",
                    instruction="",
                    status="running",
                    started_at=started,
                    last_update_at=started,
                )
            )
        self.assertEqual([t.task_id for t in self.watcher.tasks()], ["new", "old"])


class Addressing(WatcherCase):
    async def test_every_event_says_which_task_and_chat_it_is_about(self) -> None:
        await self.ingest()
        self.host.interrupt_with({"question": "may I?"})
        await self.poll()
        self.host.interrupts = {}
        self.host.thread_status = "idle"
        await self.poll()

        self.assertGreaterEqual(len(self.events), 3)
        for event in self.events:
            self.assertEqual(event.task_id, "th-1", type(event.payload).__name__)
            self.assertEqual(event.session_id, "T-parent", type(event.payload).__name__)

    async def test_a_new_thread_waits_for_its_launch_record(self) -> None:
        """The host can show a thread before the launching turn has recorded it."""
        fresh = "th-2"
        self.host.thread_ids = [fresh]
        await self.watcher._poller.discover_new_threads()
        self.assertIsNone(self.mirror.get(fresh), "not mirrored without its chat yet")

        self.watcher._ctx.launch_index.record(fresh, "T-late", "ui")
        await self.watcher._poller.discover_new_threads()
        self.assertEqual(self.mirror.get(fresh).parent_thread_id, "T-late")

    async def test_a_thread_no_chat_started_is_mirrored_in_the_end(self) -> None:
        fresh = "th-orphan"
        self.host.thread_ids = [fresh]
        for _ in range(LINK_ATTEMPTS):
            await self.watcher._poller.discover_new_threads()
            self.assertIsNone(self.mirror.get(fresh))
        await self.watcher._poller.discover_new_threads()
        self.assertIsNotNone(self.mirror.get(fresh))
        self.assertIsNone(self.mirror.get(fresh).parent_thread_id)


class OverAtOnce(WatcherCase):
    """A task can end between two looks, as one does whose model refuses it."""

    linked = False

    async def test_it_is_still_reported(self) -> None:
        self.host.thread_ids = []
        await self.poll_all()
        self.host.thread_ids = ["th-1"]
        self.link()
        self.host.run_status, self.host.run_error = "error", "ValueError: no such folder"
        await self.poll_all()
        self.assertEqual(self.payloads(), ["AsyncTaskStartedPayload", "AsyncTaskCompletedPayload"])
        self.assertEqual(self.completions[0][1:], (False, "ValueError: no such folder"))

    async def test_one_no_chat_started_is_not(self) -> None:
        self.host.thread_ids = []
        await self.poll_all()
        self.host.thread_ids, self.host.run_status = ["th-other"], "success"
        for _ in range(LINK_ATTEMPTS + 2):
            await self.poll_all()
        self.assertEqual(self.payloads(), [])

    async def test_one_from_an_earlier_session_is_not(self) -> None:
        self.host.run_status = "success"
        await self.poll_all()
        await self.poll_all()
        self.assertEqual(self.payloads(), [])

    async def poll_all(self) -> None:
        await self.watcher._poller.discover_new_threads()
        await self.poll()


class Instruction(WatcherCase):
    @staticmethod
    def _input(text: object) -> dict:
        return {"input": {"messages": [{"role": "user", "content": text}]}}

    async def test_a_task_knows_what_it_was_asked(self) -> None:
        self.host.run_kwargs = self._input("Check GPU prices")
        task = await self.ingest()
        self.assertEqual(task.instruction, "Check GPU prices")
        self.assertEqual(self.events[0].payload.instruction_preview, "Check GPU prices")

    async def test_the_full_run_is_read_when_the_listing_leaves_it_out(self) -> None:
        self.host.full_run_kwargs = self._input([{"type": "text", "text": "Summarise papers"}])
        task = await self.ingest()
        self.assertEqual(task.instruction, "Summarise papers")

    async def test_nothing_made_up_when_it_cannot_be_read(self) -> None:
        self.host.fail_on = "runs.get"
        task = await self.ingest()
        self.assertEqual(task.instruction, "")
        self.assertEqual(self.events[0].payload.instruction_preview, "")


class Cancelling(WatcherCase):
    async def test_stopping_a_running_task(self) -> None:
        await self.ingest()
        self.assertEqual(await self.watcher.cancel_task("th-1"), "cancelled")
        self.assertEqual(self.host.cancelled, ["r1"])
        self.assertEqual(self.mirror.get("th-1").status, "cancelled")
        self.assertEqual(self.payloads()[-1], "AsyncTaskCompletedPayload")

    async def test_stopping_a_task_does_not_wake_the_agent(self) -> None:
        """Told it stopped, the agent could reasonably start it again."""
        await self.ingest()
        await self.watcher.cancel_task("th-1")
        self.assertEqual(self.completions, [])

    async def test_stopping_a_task_waiting_on_a_person_drops_the_question(self) -> None:
        gone = asyncio.Event()

        async def waiting_person(_prompt):
            try:
                await asyncio.Event().wait()
            finally:
                gone.set()

        self.watcher._ctx.ask = waiting_person
        await self.ingest()
        self.host.interrupt_with({"question": "may I?"})
        await self.watcher._poll_known_tasks()
        await asyncio.sleep(0)
        self.assertEqual(await self.watcher.cancel_task("th-1"), "cancelled")
        self.assertTrue(gone.is_set(), "the question is cancelled, which clears its cards")
        self.assertEqual(self.watcher._asking, {})
        self.assertEqual(self.host.resumed, [], "and nothing answers it")

    async def test_a_task_that_cannot_be_stopped(self) -> None:
        self.assertEqual(await self.watcher.cancel_task("nope"), "unknown")
        await self.ingest()
        await self.watcher.cancel_task("th-1")
        self.assertEqual(await self.watcher.cancel_task("th-1"), "finished")

    async def test_a_run_the_host_cancelled_finishes_the_task(self) -> None:
        """`interrupted` on a run is not a pause. It stuck for the full hour."""
        await self.ingest()
        self.host.run_status = "interrupted"
        self.host.thread_status = "idle"
        await self.poll()
        self.assertEqual(self.mirror.get("th-1").status, "cancelled")
        self.assertEqual(len(self.completions), 1)


class Mirror(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _finished(task_id: str, when: float, **fields) -> MirroredTask:
        values = dict(status="success", notified=True, completed_at=when)
        return MirroredTask(
            task_id=task_id,
            agent_name="a",
            graph_id="a",
            instruction="",
            started_at=when,
            last_update_at=when,
            **{**values, **fields},
        )

    async def test_old_finished_tasks_are_let_go(self) -> None:
        mirror = AsyncTaskMirror()
        for i in range(MAX_FINISHED + 5):
            await mirror.upsert(self._finished(f"t{i}", float(i)))
        await mirror.mark_notified("t0")
        self.assertEqual(len(mirror.list_all()), MAX_FINISHED)
        self.assertIsNone(mirror.get("t4"))
        self.assertIsNotNone(mirror.get("t5"))

    async def test_nothing_is_dropped_under_the_limit(self) -> None:
        mirror = AsyncTaskMirror()
        await mirror.upsert(self._finished("t1", 1.0))
        await mirror.mark_notified("t1")
        self.assertIsNotNone(mirror.get("t1"))

    async def test_a_task_the_agent_has_not_heard_about_is_kept(self) -> None:
        mirror = AsyncTaskMirror()
        await mirror.upsert(self._finished("unread", 0.0, notified=False))
        for i in range(MAX_FINISHED + 1):
            await mirror.upsert(self._finished(f"t{i}", float(i + 1)))
        await mirror.mark_notified("t0")
        self.assertIsNotNone(mirror.get("unread"))


class Host(unittest.TestCase):
    def test_every_task_the_cap_lets_through_actually_runs(self) -> None:
        kwargs = AsyncSubagentHost(graphs={"g": object()}).server_kwargs()
        self.assertEqual(kwargs["n_jobs_per_worker"], MAX_BACKGROUND_TASKS)
        self.assertEqual(MasterDeps.__dataclass_fields__["async_max_concurrent"].default, 8)
        self.assertEqual(MAX_BACKGROUND_TASKS, 8)

    def test_a_host_that_hangs_fails_before_the_app_gives_up_on_the_daemon(self) -> None:
        host = AsyncSubagentHost(graphs={"g": object()})
        self.assertLess(host._healthcheck_timeout, 45)


class Switch(unittest.IsolatedAsyncioTestCase):
    def _flag(self, value: str | None):
        env = {k: v for k, v in os.environ.items() if k != "YUYUTSAVA_ASYNC_SUBAGENTS"}
        if value is not None:
            env["YUYUTSAVA_ASYNC_SUBAGENTS"] = value
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_on_unless_switched_off(self) -> None:
        for value, expected in (
            (None, True),
            ("", True),
            ("1", True),
            ("0", False),
            ("false", False),
            ("off", False),
        ):
            self._flag(value)
            self.assertEqual(async_host.async_subagents_enabled(), expected, repr(value))

    def test_the_daemon_and_a_chat_have_them_and_a_one_off_command_does_not(self) -> None:
        """A chat had them only when the daemon ran, though the setting said they were on:
        its agent then took the subagent that makes everybody wait."""
        self._flag(None)
        self.assertTrue(async_host.background_wanted(AsyncTaskMirror(), None))
        self.assertTrue(async_host.background_wanted(None, Inbox()))
        self.assertFalse(async_host.background_wanted(None, None))
        self._flag("0")
        self.assertFalse(async_host.background_wanted(AsyncTaskMirror(), Inbox()))

    async def test_a_chats_host_is_its_own_and_the_daemons_is_shared(self) -> None:
        used: list[str] = []

        def host(name: str):
            def start(*, factory: object) -> HostAttachment:
                used.append(name)
                return HostAttachment(url="http://h", host=None, lock=None)

            return start

        with (
            mock.patch.object(async_host, "private_host", host("private")),
            mock.patch.object(async_host, "acquire_or_attach_host", host("shared")),
            mock.patch.object(async_host, "chat_model"),
        ):
            for mirror in (None, AsyncTaskMirror()):
                made = await async_host.start_background(
                    None, None, [], async_host.BackgroundStores(), None, mirror=mirror
                )
                self.assertEqual(made.host_url, "http://h")
        self.assertEqual(used, ["private", "shared"])


class HostFailure(unittest.IsolatedAsyncioTestCase):
    async def test_a_chat_carries_on_without_a_host(self) -> None:
        with (
            mock.patch.object(async_host, "chat_model"),
            mock.patch.object(async_host, "acquire_or_attach_host", side_effect=RuntimeError("no")),
        ):
            background = await async_host.start_background(
                mock.Mock(), None, [], async_host.BackgroundStores(), mock.Mock()
            )
        self.assertIsNone(background.host_url)
        self.assertIsNone(background.mirror)

    async def test_the_daemon_boots_without_a_host(self) -> None:
        from yuyutsava.async_subagents.launch_index import LaunchIndex  # noqa: PLC0415
        from yuyutsava.daemon import bootstrap  # noqa: PLC0415

        with (
            mock.patch.dict(os.environ, {"YUYUTSAVA_ASYNC_SUBAGENTS": "1"}),
            mock.patch.object(bootstrap, "acquire_or_attach_host", side_effect=RuntimeError("no")),
        ):
            subs = await bootstrap.build_async_subagents(
                bg_subagent_list=[],
                models=None,
                checkpointer=None,
                stores=None,
                channels=None,
                task_queue=asyncio.Queue(),
                launch_index=LaunchIndex(),
                inbox=Inbox(),
            )
        self.assertTrue(subs.enabled)
        self.assertFalse(subs.available, "background delegation isn't offered")

    async def test_the_chat_counts_tasks_in_the_mirror_the_watcher_keeps(self) -> None:
        mirror = AsyncTaskMirror()
        attachment = mock.Mock(url="http://127.0.0.1:1", host=None)
        with (
            mock.patch.object(async_host, "chat_model"),
            mock.patch.object(async_host, "acquire_or_attach_host", return_value=attachment),
        ):
            background = await async_host.start_background(
                mock.Mock(), None, [], async_host.BackgroundStores(), mock.Mock(), mirror=mirror
            )
        self.assertIs(background.mirror, mirror)
