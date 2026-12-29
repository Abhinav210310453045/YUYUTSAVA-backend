"""Unit tests for YuyutsavaCompactionMiddleware.

Covers the correctness requirements called out in the master plan:
- trigger math (no compaction under threshold),
- pinned task message survives every cycle,
- an AIMessage with (parallel) tool_calls is never separated from its
  ToolMessages by the cut,
- summaries persist to the ThreadSummaryStore,
- empty-history resume re-injects the latest persisted summary,
- after repeated cycles the model input still contains the session intent.

Run:  .venv/bin/python -m pytest test/context/test_compaction.py
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import patch

from google.api_core.exceptions import ResourceExhausted
from langchain_core.exceptions import ContextOverflowError
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)

from yuyutsava.context.compaction import SummarySinks, YuyutsavaCompactionMiddleware
from yuyutsava.context.config import ContextSettings
from yuyutsava.context.summary_store_unified import sqlite_summary_store

FAKE_SUMMARY = (
    "## SESSION INTENT\nOrganize the downloads folder.\n"
    "## DECISIONS MADE\nGroup by file type.\n"
    "## WORK COMPLETED\nMoved 12 PDFs.\n"
    "## ARTIFACTS\nart_TEST123\n"
    "## CURRENT STATE / NEXT STEP\nMove images next.\n"
    "## OPEN QUESTIONS\nNone\n"
)

TASK = HumanMessage(content="[event] fs.changed | organize my downloads folder")


def _mw(
    settings: ContextSettings,
    summary_store=None,
    memory_sink=None,
    on_evicted=None,
) -> YuyutsavaCompactionMiddleware:
    model = FakeListChatModel(responses=[FAKE_SUMMARY] * 10)
    return YuyutsavaCompactionMiddleware(
        model=model,
        settings=settings,
        sinks=SummarySinks(store=summary_store, memory=memory_sink, on_evicted=on_evicted),
        role="test",
    )


class _Refusing(FakeListChatModel):
    """A model whose provider says no."""

    async def _agenerate(self, *args, **kwargs):
        raise ResourceExhausted("429 quota")

    async def _astream(self, *args, **kwargs):
        raise ResourceExhausted("429 quota")
        yield


def _turn(i: int, chars: int = 400) -> list:
    """One AI tool-call turn + its ToolMessage + a closing AI message."""
    return [
        AIMessage(
            content="",
            tool_calls=[{"name": "tr_read_file", "args": {}, "id": f"tc-{i}"}],
        ),
        ToolMessage(content="x" * chars, tool_call_id=f"tc-{i}", name="tr_read_file"),
        AIMessage(content=f"observed result {i} " + "y" * 50),
    ]


def _assert_tool_pairs_intact(testcase: unittest.TestCase, messages: list) -> None:
    """Every ToolMessage in the rewritten state must have its AIMessage."""
    ai_call_ids = {
        tc["id"] for m in messages if isinstance(m, AIMessage) for tc in (m.tool_calls or [])
    }
    for m in messages:
        if isinstance(m, ToolMessage):
            testcase.assertIn(
                m.tool_call_id,
                ai_call_ids,
                f"orphaned ToolMessage {m.tool_call_id} after compaction",
            )


class ASummaryNoModelWouldWrite(unittest.IsolatedAsyncioTestCase):
    """LangChain replaces the conversation with "Error generating summary: …" here."""

    SMALL = ContextSettings(max_input_tokens=600, compact_fraction=0.5, keep_messages=4)

    def _mw(self, own: object | None) -> YuyutsavaCompactionMiddleware:
        active = None if own is None else SimpleNamespace(model=own, context_window=600)
        return YuyutsavaCompactionMiddleware(
            model=_Refusing(responses=[""]), settings=self.SMALL, active=lambda _thread: active
        )

    def _messages(self) -> list:
        return [TASK, *(m for i in range(8) for m in _turn(i))]

    async def test_is_written_by_the_model_the_turn_runs_on(self) -> None:
        mw = self._mw(FakeListChatModel(responses=[FAKE_SUMMARY]))
        update = await mw.abefore_model({"messages": self._messages()}, None)
        self.assertIn("Moved 12 PDFs.", str(update["messages"]))

    async def test_or_the_messages_stay(self) -> None:
        for own in (None, _Refusing(responses=[""])):
            with self.subTest(own=own):
                state = {"messages": self._messages()}
                self.assertIsNone(await self._mw(own).abefore_model(state, None))

    async def test_an_empty_one_is_no_summary(self) -> None:
        mw = YuyutsavaCompactionMiddleware(
            model=FakeListChatModel(responses=["  "]), settings=self.SMALL
        )
        self.assertIsNone(await mw.abefore_model({"messages": self._messages()}, None))

    async def test_a_prompt_too_long_then_stays_too_long(self) -> None:
        handler = mock.AsyncMock(side_effect=ContextOverflowError("prompt is too long"))
        request = SimpleNamespace(messages=self._messages())
        with self.assertRaises(ContextOverflowError):
            await self._mw(None).awrap_model_call(request, handler)
        self.assertEqual(handler.await_count, 1)


class CompactionTriggerTests(unittest.IsolatedAsyncioTestCase):
    def test_trigger_math(self) -> None:
        s = ContextSettings(max_input_tokens=1000, compact_fraction=0.7)
        self.assertEqual(s.compact_trigger_tokens, 700)

    async def test_no_compaction_under_threshold(self) -> None:
        mw = _mw(ContextSettings(max_input_tokens=100_000, keep_messages=4))
        state = {"messages": [TASK, *(_turn(1))]}
        self.assertIsNone(await mw.abefore_model(state, None))

    async def test_compaction_pins_task_and_keeps_tail(self) -> None:
        mw = _mw(ContextSettings(max_input_tokens=600, compact_fraction=0.5, keep_messages=4))
        messages = [TASK]
        for i in range(8):
            messages.extend(_turn(i))
        state = {"messages": messages}

        update = await mw.abefore_model(state, None)
        self.assertIsNotNone(update)
        new = update["messages"]

        self.assertIsInstance(new[0], RemoveMessage)
        rebuilt = new[1:]
        # Pinned task message survives verbatim at the head.
        self.assertIs(rebuilt[0], TASK)
        # A summary message exists and carries the structured sections.
        summaries = [
            m
            for m in rebuilt
            if isinstance(m, HumanMessage) and "## SESSION INTENT" in str(m.content)
        ]
        self.assertEqual(len(summaries), 1)
        # The rewritten history is strictly smaller than the original.
        self.assertLess(len(rebuilt), len(messages))
        _assert_tool_pairs_intact(self, rebuilt)

    async def test_it_says_which_messages_are_left(self) -> None:
        """Recall gives the others search words, so an id missed here is a turn
        that is hard to find, and one too many is a wasted model call."""
        told = []
        mw = _mw(
            ContextSettings(max_input_tokens=600, compact_fraction=0.5, keep_messages=4),
            on_evicted=lambda thread, in_view: told.append(in_view),
        )
        messages = [TASK, *(m for i in range(8) for m in _turn(i))]
        update = await mw.abefore_model({"messages": messages}, None)
        ids = {m.id for m in messages}
        self.assertEqual(told, [[m.id for m in update["messages"][1:] if m.id in ids]])
        self.assertLess(len(told[0]), len(messages))

    async def test_parallel_tool_calls_never_split(self) -> None:
        mw = _mw(ContextSettings(max_input_tokens=600, compact_fraction=0.5, keep_messages=3))
        messages = [TASK]
        for i in range(4):
            messages.extend(_turn(i))
        # Parallel tool-call turn positioned so a naive cut lands inside it.
        messages.append(
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "ws_a", "args": {}, "id": "par-1"},
                    {"name": "ws_b", "args": {}, "id": "par-2"},
                ],
            )
        )
        messages.append(ToolMessage(content="a" * 300, tool_call_id="par-1", name="ws_a"))
        messages.append(ToolMessage(content="b" * 300, tool_call_id="par-2", name="ws_b"))
        messages.append(AIMessage(content="done with parallel work"))

        update = await mw.abefore_model({"messages": messages}, None)
        self.assertIsNotNone(update)
        _assert_tool_pairs_intact(self, update["messages"][1:])


class CompactionPersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.summary_store = sqlite_summary_store(Path(self._tmp.name) / "state.db")

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_summary_persisted_with_sections(self) -> None:
        mw = _mw(
            ContextSettings(max_input_tokens=600, compact_fraction=0.5, keep_messages=4),
            summary_store=self.summary_store,
        )
        messages = [TASK]
        for i in range(8):
            messages.extend(_turn(i))

        with patch("yuyutsava.context.compaction.thread_id_from_runtime", return_value="t-persist"):
            update = await mw.abefore_model({"messages": messages}, None)

        self.assertIsNotNone(update)
        row = await self.summary_store.latest("t-persist")
        self.assertIsNotNone(row)
        self.assertEqual(row.version, 1)
        for section in (
            "## SESSION INTENT",
            "## DECISIONS MADE",
            "## WORK COMPLETED",
            "## CURRENT STATE / NEXT STEP",
            "## OPEN QUESTIONS",
        ):
            self.assertIn(section, row.summary)

    async def test_summary_embedded_into_memory_sink(self) -> None:
        captured: list[dict] = []

        class _Sink:
            async def add(self, **kwargs):
                captured.append(kwargs)
                return "mem_x"

        mw = _mw(
            ContextSettings(max_input_tokens=600, compact_fraction=0.5, keep_messages=4),
            summary_store=self.summary_store,
            memory_sink=_Sink(),
        )
        messages = [TASK]
        for i in range(8):
            messages.extend(_turn(i))
        with patch("yuyutsava.context.compaction.thread_id_from_runtime", return_value="t-mem"):
            await mw.abefore_model({"messages": messages}, None)

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["kind"], "summary")
        self.assertIn("## SESSION INTENT", captured[0]["text"])

    async def test_resume_injects_latest_summary(self) -> None:
        await self.summary_store.put("t-resume", FAKE_SUMMARY)
        await self.summary_store.put("t-resume", FAKE_SUMMARY + "v2 marker")
        mw = _mw(ContextSettings(), summary_store=self.summary_store)

        with patch("yuyutsava.context.compaction.thread_id_from_runtime", return_value="t-resume"):
            update = await mw.abefore_agent({"messages": [TASK]}, None)

        self.assertIsNotNone(update)
        injected = update["messages"][0]
        self.assertIsInstance(injected, SystemMessage)
        self.assertIn("v2 marker", injected.content)

    async def test_resume_noop_with_history_or_no_summary(self) -> None:
        mw = _mw(ContextSettings(), summary_store=self.summary_store)
        with patch("yuyutsava.context.compaction.thread_id_from_runtime", return_value="t-fresh"):
            # Fresh thread, no stored summary.
            self.assertIsNone(await mw.abefore_agent({"messages": [TASK]}, None))
        await self.summary_store.put("t-live", FAKE_SUMMARY)
        with patch("yuyutsava.context.compaction.thread_id_from_runtime", return_value="t-live"):
            # Live history present — no injection.
            state = {"messages": [TASK, AIMessage(content="working")]}
            self.assertIsNone(await mw.abefore_agent(state, None))


class ThreeCycleContinuityTests(unittest.IsolatedAsyncioTestCase):
    """The headline requirement: after 3 compaction cycles the model input
    still contains the original task and a structured summary."""

    async def test_three_cycles_keep_session_intent(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        store = sqlite_summary_store(Path(self._tmp.name) / "state.db")
        mw = _mw(
            ContextSettings(max_input_tokens=600, compact_fraction=0.5, keep_messages=4),
            summary_store=store,
        )

        messages: list = [TASK]
        with patch("yuyutsava.context.compaction.thread_id_from_runtime", return_value="t-3cycles"):
            turn = 0
            for _cycle in range(3):
                # Grow the conversation until compaction fires.
                update = None
                while update is None:
                    messages.extend(_turn(turn))
                    turn += 1
                    update = await mw.abefore_model({"messages": messages}, None)
                messages = update["messages"][1:]  # drop RemoveMessage marker

                # After every cycle the model would still see the task + intent.
                self.assertIs(messages[0], TASK)
                self.assertTrue(
                    any("## SESSION INTENT" in str(m.content) for m in messages),
                    "summary with session intent missing after compaction",
                )
                _assert_tool_pairs_intact(self, messages)

        row = await store.latest("t-3cycles")
        self.assertEqual(row.version, 3)


class OverflowFallback(unittest.IsolatedAsyncioTestCase):
    """A call refused as too long is summarized and retried once; the state compacts next."""

    def _request(self, messages: list):
        from langchain.agents.middleware import ModelRequest

        return ModelRequest(model=FakeListChatModel(responses=["x"]), messages=messages)

    def _history(self) -> list:
        messages = [TASK]
        for i in range(8):
            messages.extend(_turn(i))
        return messages

    async def test_retries_once_with_older_messages_summarized(self) -> None:
        from langchain_core.exceptions import ContextOverflowError

        mw = _mw(ContextSettings(max_input_tokens=1_000_000, keep_messages=4))
        sent: list[list] = []

        async def handler(request):
            sent.append(request.messages)
            if len(sent) == 1:
                raise ContextOverflowError("prompt is too long")
            return "answered"

        history = self._history()
        with patch("yuyutsava.context.compaction.thread_id_from_runtime", return_value="t-over"):
            self.assertEqual(await mw.awrap_model_call(self._request(history), handler), "answered")
            # The thread's own state compacts before its next call, under the trigger or not.
            update = await mw.abefore_model({"messages": history}, None)

        self.assertEqual(len(sent), 2)
        self.assertLess(len(sent[1]), len(history))
        self.assertIs(sent[1][0], TASK)
        self.assertTrue(any("## SESSION INTENT" in str(m.content) for m in sent[1]))
        _assert_tool_pairs_intact(self, sent[1])
        self.assertIsNotNone(update)

    async def test_any_other_error_is_not_its_business(self) -> None:
        mw = _mw(ContextSettings(keep_messages=4))

        async def handler(request):
            raise ValueError("tool schema is invalid")

        with self.assertRaises(ValueError):
            await mw.awrap_model_call(self._request(self._history()), handler)

    async def test_nothing_to_cut_lets_the_overflow_stand(self) -> None:
        from langchain_core.exceptions import ContextOverflowError

        mw = _mw(ContextSettings(keep_messages=20))

        async def handler(request):
            raise ContextOverflowError("prompt is too long")

        with self.assertRaises(ContextOverflowError):
            await mw.awrap_model_call(self._request([TASK, *_turn(0)]), handler)


if __name__ == "__main__":
    unittest.main()
