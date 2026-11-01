"""Thinking reaches every surface as two events, whichever provider thought.

``thinking`` carries it as it arrives, and is not kept. ``thinking_done`` closes each
model call with all of it, so a viewer who joined late or fell behind still has it.
Driven through the real ``astream_agent_iter`` over a stand-in graph that yields what
LangGraph yields, because the two streams it reads arrive separately.
"""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from yuyutsava.core.streaming import StreamEvent, astream_agent_iter
from yuyutsava.daemon.turn_registry import EPHEMERAL_TYPES, ThreadChannel

_META = {"langgraph_node": "model", "langgraph_checkpoint_ns": "model:1"}
_SUMMARY = {**_META, "lc_source": "summarization"}


def thought(text: str, *, id: str = "a1") -> tuple[str, tuple[AIMessageChunk, dict]]:
    chunk = AIMessageChunk(content=[{"type": "thinking", "thinking": text}], id=id)
    return "messages", (chunk, _META)


def said(text: str, *, id: str = "a1", meta: dict = _META) -> tuple[str, tuple]:
    return "messages", (AIMessageChunk(content=text, id=id), meta)


def finished(message: Any, node: str = "model") -> tuple[str, dict]:
    return "updates", {node: {"messages": [message]}}


def _reply(id: str = "a1", *, tokens: int | None = 120, text: str = "Done", **kwargs) -> AIMessage:
    usage = {"input_tokens": 10, "output_tokens": 200, "total_tokens": 210}
    if tokens is not None:
        usage["output_token_details"] = {"reasoning": tokens}
    return AIMessage(
        id=id,
        content=[{"type": "thinking", "thinking": "I think so"}, {"type": "text", "text": text}],
        usage_metadata=usage,
        **kwargs,
    )


class _Graph:
    def __init__(self, *events: Any) -> None:
        self._events = events

    async def astream(self, *_: Any, **__: Any):
        for event in self._events:
            yield event


def run(*events: Any) -> list[StreamEvent]:
    async def go() -> list[StreamEvent]:
        seen = []
        async for event in astream_agent_iter(_Graph(*events), "hi", thread_id="t"):
            seen.append(event)
        return seen

    return asyncio.run(go())


def kinds(events: list[StreamEvent]) -> list[str]:
    return [e.kind for e in events if e.kind not in ("final", "notice")]


class ThinkingEvents(unittest.TestCase):
    def test_a_call_that_thinks_ends_with_all_of_it(self) -> None:
        events = run(thought("I think "), thought("so"), said("Done"), finished(_reply()))
        self.assertEqual(kinds(events), ["thinking", "thinking", "token", "thinking_done"])
        done = next(e for e in events if e.kind == "thinking_done")
        self.assertEqual(done.data["text"], "I think so")
        self.assertEqual(done.data["tokens"], 120)
        self.assertIs(done.data["exact"], True)
        self.assertGreaterEqual(done.data["seconds"], 0)

    def test_thinking_never_reaches_the_reply(self) -> None:
        events = run(thought("secret"), said("Done"), finished(_reply()))
        tokens = "".join(e.data["text"] for e in events if e.kind == "token")
        self.assertEqual(tokens, "Done")

    def test_it_closes_before_the_tool_call_of_the_same_reply(self) -> None:
        """On screen a tool call closes the message, and the thinking belongs to it."""
        call = _reply(tool_calls=[{"name": "t", "args": {}, "id": "c1"}])
        events = run(thought("hm"), finished(call))
        self.assertEqual(kinds(events), ["thinking", "thinking_done", "tool_call"])

    def test_a_count_with_no_text_still_shows(self) -> None:
        """Gemini can think and return no thought parts: there is still a cost to show."""
        hidden = AIMessage(
            id="a1",
            content="Done",
            usage_metadata={
                "input_tokens": 1,
                "output_tokens": 300,
                "total_tokens": 301,
                "output_token_details": {"reasoning": 250},
            },
        )
        done = next(e for e in run(said("Done"), finished(hidden)) if e.kind == "thinking_done")
        self.assertEqual((done.data["text"], done.data["tokens"]), ("", 250))

    def test_with_no_count_it_is_marked_as_an_estimate(self) -> None:
        events = run(thought("x" * 400), finished(_reply(tokens=None)))
        done = next(e for e in events if e.kind == "thinking_done")
        self.assertIs(done.data["exact"], False)
        self.assertGreater(done.data["tokens"], 0)

    def test_a_reply_with_no_thinking_says_nothing_about_it(self) -> None:
        plain = AIMessage(id="a1", content="Done")
        self.assertEqual(kinds(run(said("Done"), finished(plain))), ["token"])

    def test_each_call_of_a_turn_has_its_own(self) -> None:
        events = run(
            thought("first", id="a1"),
            finished(_reply("a1", tool_calls=[{"name": "t", "args": {}, "id": "c1"}])),
            finished(ToolMessage("out", tool_call_id="c1", name="t"), node="tools"),
            thought("second", id="a2"),
            said("Done", id="a2"),
            finished(_reply("a2")),
        )
        self.assertEqual(sum(e.kind == "thinking_done" for e in events), 2)


class ACompaction(unittest.TestCase):
    def test_handing_back_a_reply_does_not_report_it_again(self) -> None:
        reply = _reply()
        events = run(thought("hm"), said("Done"), finished(reply), finished(reply, "compaction"))
        self.assertEqual(sum(e.kind == "thinking_done" for e in events), 1)

    def test_handing_back_an_earlier_turns_reply_does_not_report_it_at_all(self) -> None:
        events = run(said("Done", id="now"), finished(_reply("old"), "compaction"))
        self.assertEqual(sum(e.kind == "thinking_done" for e in events), 0)

    def test_a_summary_is_neither_a_thought_nor_a_reply(self) -> None:
        chunk = AIMessageChunk(content=[{"type": "thinking", "thinking": "summing up"}], id="s")
        events = run(
            ("messages", (chunk, _SUMMARY)),
            said("The conversation so far", id="s", meta=_SUMMARY),
            said("Done", id="a1"),
            finished(AIMessage(id="a1", content="Done")),
        )
        self.assertEqual([e.data["text"] for e in events if e.kind == "token"], ["Done"])
        self.assertFalse(any(e.kind == "thinking" for e in events))


class TheReplayRing(unittest.TestCase):
    def test_a_long_think_cannot_push_the_reply_out(self) -> None:
        self.assertIn("thinking", EPHEMERAL_TYPES)
        channel = ThreadChannel("t")
        channel.emit({"type": "token", "text": "the reply"})
        for _ in range(2000):
            channel.emit({"type": "thinking", "text": "hm"})
        self.assertEqual([f["type"] for f in channel.ring], ["token"])

    def test_what_a_think_came_to_is_kept(self) -> None:
        self.assertNotIn("thinking_done", EPHEMERAL_TYPES)


if __name__ == "__main__":
    unittest.main()
