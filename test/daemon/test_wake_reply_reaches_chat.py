"""A background task finishing wakes the agent, and the reply must reach the chat.

The reply runs on the orchestrator loop, but people read a conversation through
its thread channel. Before this was wired, the reply was written to the thread
and posted to the daemon-wide stream, so an open chat never showed it.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from langchain_core.messages import HumanMessage

from yuyutsava.conversation.repair import is_internal
from yuyutsava.core.streaming import StreamEvent
from yuyutsava.daemon.channels import ChannelRouter
from yuyutsava.daemon.orchestrator_loop import LoopServices, OrchestratorLoop
from yuyutsava.daemon.triage_loop import OrchestratorTask
from yuyutsava.daemon.turn_registry import TurnRegistry
from yuyutsava.llm.failures import ModelGaveUp, Words
from yuyutsava.llm.quirks.retrying import Waiting
from yuyutsava.llm.trouble import Kind, Trouble
from yuyutsava.storage.task_registry import TaskRegistry
from yuyutsava.storage.task_store_unified import sqlite_task_store


def _task(**overrides) -> OrchestratorTask:
    fields = dict(
        proposal_id="",
        event_id="e1",
        topic="subagent_completion",
        summary="done",
        instruction="",
        subagent_hint="",
        urgency=2,
        kind="subagent_completed",
        parent_thread_id="T-chat",
        completion={"task_id": "t1", "agent_name": "a", "ok": True, "summary": "s"},
    )
    return OrchestratorTask(**{**fields, **overrides})


class WakeReply(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.turns = TurnRegistry()
        self.loop = OrchestratorLoop(
            task_queue=None,
            channels=ChannelRouter(channels=[]),
            store=SimpleNamespace(),
            orchestrator_model=object(),
            deps=SimpleNamespace(skill_registry=None, async_task_mirror=None, memory_store=None),
            orchestrator_token_budget=1000,
            services=LoopServices(
                task_registry=TaskRegistry(sqlite_task_store(Path(self._tmp.name) / "state.db")),
                turns=self.turns,
            ),
        )
        self.messages: list = []

    def _run(self, *events, raises: Exception | None = None):
        async def fake_stream(graph, message, **_kw):
            self.messages.append(message)
            for event in events:
                yield event
            if raises is not None:
                raise raises

        for target, value in (
            ("build_orchestrator", mock.Mock(return_value=object())),
            ("astream_agent_iter", fake_stream),
        ):
            patcher = mock.patch(f"yuyutsava.daemon.orchestrator_loop.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _frames(self, thread_id: str = "T-chat") -> list[dict]:
        return list(self.turns.channel(thread_id).ring)

    async def test_the_reply_streams_into_the_open_chat_as_a_turn(self) -> None:
        self._run(
            StreamEvent(kind="token", data={"text": "It is done."}),
            StreamEvent(kind="final", data={"text": "It is done."}),
        )
        await self.loop._run_task(_task())

        frames = self._frames()
        self.assertEqual([f["type"] for f in frames], ["turn_start", "token", "final", "turn_end"])
        self.assertEqual(frames[0]["text"], "", "no user bubble: nobody typed this")
        self.assertEqual(frames[0]["run_id"], frames[-1]["run_id"])
        self.assertEqual(frames[-1]["status"], "done")
        self.assertEqual(frames[1]["text"], "It is done.")

    async def test_the_turn_ends_even_when_the_reply_fails(self) -> None:
        """A chat left mid-turn would show the agent working for ever."""
        self._run(StreamEvent(kind="token", data={"text": "hal"}), raises=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            await self.loop._run_task(_task())
        frames = self._frames()
        self.assertEqual(frames[-1]["type"], "turn_end")
        self.assertEqual(frames[-1]["status"], "failed")

    async def test_a_model_that_never_answers_is_said_in_the_chat(self) -> None:
        self._run(raises=ModelGaveUp(Words("Gemini is busy", "Too many requests.")))
        with self.assertRaises(ModelGaveUp):
            await self.loop._run_task(_task())
        notice = next(f for f in self._frames() if f["type"] == "notice")
        self.assertEqual(notice["level"], "error")
        self.assertIn("A background task finished", notice["text"])
        self.assertIn("Tasks", notice["text"])

    async def test_waiting_for_the_model_is_said_once(self) -> None:
        listeners: list = []
        stop = mock.Mock()

        async def slow(graph, message, **_kw):
            for thread_id in ("T-chat", "T-chat", "T-other"):
                waiting = Waiting(
                    model="gemini-4-hydrogen",
                    trouble=Trouble(Kind.BUSY),
                    delay=2.0,
                    attempt=1,
                    thread_id=thread_id,
                )
                for heard in listeners:
                    heard(waiting)
            yield StreamEvent(kind="final", data={"text": "ok"})

        self._run()
        loop = "yuyutsava.daemon.orchestrator_loop"
        with (
            mock.patch(f"{loop}.astream_agent_iter", slow),
            mock.patch(f"{loop}.add_wait_listener", lambda heard: listeners.append(heard) or stop),
        ):
            await self.loop._run_task(_task())
        stop.assert_called_once()
        notices = [f["text"] for f in self._frames() if f["type"] == "notice"]
        self.assertEqual(notices, ["Gemini 4 Hydrogen is busy. Still trying."])

    async def test_the_wake_prompt_is_kept_out_of_the_chat_history(self) -> None:
        self._run(StreamEvent(kind="final", data={"text": "ok"}))
        await self.loop._run_task(_task())
        message = self.messages[0]
        self.assertIsInstance(message, HumanMessage)
        self.assertTrue(is_internal(message.additional_kwargs))

    async def test_a_viewer_attached_to_the_chat_receives_it_live(self) -> None:
        queue: asyncio.Queue = asyncio.Queue()
        self.turns.channel("T-chat").subscribers.add(queue)
        self._run(StreamEvent(kind="final", data={"text": "ok"}))
        await self.loop._run_task(_task())
        self.assertEqual(queue.get_nowait()["type"], "turn_start")

    async def test_an_ordinary_task_touches_no_chat(self) -> None:
        self._run(StreamEvent(kind="final", data={"text": "ok"}))
        await self.loop._run_task(_task(kind="normal", parent_thread_id=None))
        self.assertIsInstance(self.messages[0], str)
        self.assertEqual(self._frames(), [])
