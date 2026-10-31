"""A tool result says which call it answers, and whether it worked.

The app draws one block per call. Two parallel reads share a tool name, so a
result matched by name can land on the wrong block, and a surface can only mark
a failure it is told about.
"""

from __future__ import annotations

import unittest
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from yuyutsava.core.streaming import astream_agent_iter


class _Scripted:
    """Replays one stream pass, the shape ``agent.astream`` yields."""

    def __init__(self, messages: list[Any]) -> None:
        self._messages = messages

    async def astream(self, inp: Any, config: Any = None, stream_mode: Any = None):
        for m in self._messages:
            node = "tools" if isinstance(m, ToolMessage) else "model"
            yield ("updates", {node: {"messages": [m]}})


async def _events(*messages: Any) -> list[Any]:
    agent = _Scripted(list(messages))
    return [ev async for ev in astream_agent_iter(agent, "hi", thread_id="t")]


def _call(name: str, call_id: str) -> dict:
    return {"name": name, "args": {"path": call_id}, "id": call_id, "type": "tool_call"}


class ToolEventIds(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_calls_to_one_tool_are_told_apart(self) -> None:
        events = await _events(
            AIMessage(
                content="", tool_calls=[_call("tr_read_file", "a"), _call("tr_read_file", "b")]
            ),
            ToolMessage(content="second", tool_call_id="b", name="tr_read_file"),
            ToolMessage(content="first", tool_call_id="a", name="tr_read_file"),
        )
        calls = [e.data for e in events if e.kind == "tool_call"]
        results = [e.data for e in events if e.kind == "tool_result"]
        self.assertEqual([c["id"] for c in calls], ["a", "b"])
        self.assertEqual({r["id"]: r["preview"] for r in results}, {"a": "first", "b": "second"})

    async def test_a_result_says_whether_it_worked(self) -> None:
        events = await _events(
            ToolMessage(content="fine", tool_call_id="ok", name="tr_ls"),
            ToolMessage(content="boom", tool_call_id="raised", name="tr_ls", status="error"),
            ToolMessage(content='{"status": "denied"}', tool_call_id="denied", name="tr_ls"),
        )
        failed = {e.data["id"]: e.data["error"] for e in events if e.kind == "tool_result"}
        self.assertEqual(failed, {"ok": False, "raised": True, "denied": True})


if __name__ == "__main__":
    unittest.main()
