"""A background task whose model doesn't answer: it says so, stops with a reason, carries on.

Driven against :class:`~test.async_subagents.fake_host.FakeHost`.
"""

from __future__ import annotations

from unittest import mock

from test.async_subagents.test_watcher_behaviour import WatcherCase
from yuyutsava.llm.failures import ModelGaveUp, Words
from yuyutsava.llm.quirks.retrying import Waiting
from yuyutsava.llm.switch import MODEL_HEADER
from yuyutsava.llm.trouble import Kind, Trouble

BUSY = Trouble(Kind.BUSY)
GAVE_UP = f"{ModelGaveUp.__name__}: Gemini 4 Hydrogen is busy. Google is getting too many requests."


def _waiting(thread_id: str = "th-1", trouble: Trouble = BUSY) -> Waiting:
    return Waiting(
        model="gemini-4-hydrogen", trouble=trouble, delay=4.0, attempt=2, thread_id=thread_id
    )


class WaitingForTheModel(WatcherCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.host.messages = []
        await self.ingest()
        self.events.clear()

    def told(self) -> list[tuple[str, str]]:
        return [(e.payload.kind_hint, e.payload.text) for e in self.events]

    async def test_is_said_once_however_often_it_is_tried(self) -> None:
        for _ in range(3):
            self.watcher._ctx.note_wait(_waiting())
            await self.poll()
        self.assertEqual(self.told(), [("waiting", "Gemini 4 Hydrogen is busy")])
        self.assertEqual(self.mirror.get("th-1").waiting, "Gemini 4 Hydrogen is busy")
        self.assertEqual(self.mirror.get("th-1").status, "running")

    async def test_is_over_once_the_task_gets_on(self) -> None:
        self.watcher._ctx.note_wait(_waiting())
        await self.poll()
        self.host.messages = [{"role": "assistant", "content": "Here is the first part"}]
        await self.poll()
        self.assertEqual(self.mirror.get("th-1").waiting, "")
        self.assertEqual(self.told()[-1], ("text", "Here is the first part"))

    async def test_of_a_chat_is_not_a_tasks(self) -> None:
        self.watcher._ctx.note_wait(_waiting(thread_id="T-parent"))
        await self.poll()
        self.assertEqual(self.told(), [])

    async def test_is_heard_only_while_the_watcher_runs(self) -> None:
        stop_listening = mock.Mock()
        with mock.patch(
            "yuyutsava.async_subagents.watcher.health.add_wait_listener",
            return_value=stop_listening,
        ) as listen:
            await self.watcher.start()
            listen.assert_called_once()
            stop_listening.assert_not_called()
            await self.watcher.shutdown()
        stop_listening.assert_called_once()


class Stopped(WatcherCase):
    async def stop(self, reason: str = GAVE_UP) -> None:
        await self.ingest()
        self.host.run_status, self.host.run_error = "error", reason
        await self.poll()

    async def test_the_reason_is_the_one_a_person_can_read(self) -> None:
        await self.stop()
        task = self.mirror.get("th-1")
        self.assertTrue(task.model_failed)
        self.assertEqual(
            task.error, "Gemini 4 Hydrogen is busy. Google is getting too many requests."
        )
        self.assertTrue(self.events[-1].payload.model_failed)

    async def test_the_reason_is_found_where_the_host_keeps_it(self) -> None:
        self.host.thread_error = {"error": "ModelGaveUp", "message": "Gemini 4 Hydrogen is busy."}
        await self.stop("")
        task = self.mirror.get("th-1")
        self.assertEqual((task.error, task.model_failed), ("Gemini 4 Hydrogen is busy.", True))

    async def test_another_failure_is_not_the_models(self) -> None:
        await self.stop("ValueError: no such folder")
        self.assertFalse(self.mirror.get("th-1").model_failed)
        self.assertFalse(self.events[-1].payload.model_failed)

    async def test_the_marker_is_what_the_host_reports(self) -> None:
        """The host names an exception by its class: the two must not drift apart."""
        gone = ModelGaveUp(Words("Gemini 4 Hydrogen is busy", "It is popular."))
        await self.stop(f"{type(gone).__name__}: {gone}")
        self.assertEqual(self.mirror.get("th-1").error, "Gemini 4 Hydrogen is busy. It is popular.")


class CarryingOn(WatcherCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.host.messages = [{"role": "assistant", "content": "Found three files"}]
        await self.ingest()
        self.host.run_status, self.host.run_error = "error", GAVE_UP
        await self.poll()
        self.events.clear()

    async def test_runs_the_same_thread_from_where_it_stopped(self) -> None:
        self.assertEqual(await self.watcher.continue_task("th-1"), "started")
        run = self.host.resumed[-1]
        self.assertEqual(run["thread_id"], "th-1")
        self.assertIsNone(run["input"], "nothing new is said to it")
        self.assertIsNone(run["headers"])
        task = self.mirror.get("th-1")
        self.assertEqual((task.status, task.error, task.model_failed), ("running", None, False))
        self.assertIsNone(task.completed_at)

    async def test_on_the_model_the_user_picked(self) -> None:
        await self.watcher.continue_task("th-1", "flash")
        self.assertEqual(self.host.resumed[-1]["headers"], {MODEL_HEADER: "flash"})

    async def test_does_not_repeat_what_it_had_done(self) -> None:
        await self.watcher.continue_task("th-1")
        self.host.run_status, self.host.run_error = "running", None
        self.host.messages.append({"role": "assistant", "content": "Now the fourth"})
        await self.poll()
        self.assertEqual(
            self.payloads(), ["AsyncTaskStartedPayload", "AsyncTaskProgressPayload"], self.events
        )
        self.assertEqual(self.events[-1].payload.text, "Now the fourth")

    async def test_its_ending_is_told_to_whoever_asked_for_it(self) -> None:
        self.assertEqual(len(self.completions), 1)
        await self.watcher.continue_task("th-1")
        self.host.run_status, self.host.run_error = "success", None
        await self.poll()
        self.assertEqual([ok for _task, ok, _summary in self.completions], [False, True])

    async def test_one_that_is_running_or_unknown_is_left_alone(self) -> None:
        self.assertEqual(await self.watcher.continue_task("nope"), "unknown")
        await self.watcher.continue_task("th-1")
        self.assertEqual(await self.watcher.continue_task("th-1"), "running")
        self.assertEqual(len(self.host.resumed), 1)

    async def test_a_host_that_refuses_leaves_it_stopped(self) -> None:
        self.host.fail_on = "runs.create"
        self.assertEqual(await self.watcher.continue_task("th-1"), "failed")
        self.assertEqual(self.mirror.get("th-1").status, "error")
        self.assertEqual(self.events, [])
