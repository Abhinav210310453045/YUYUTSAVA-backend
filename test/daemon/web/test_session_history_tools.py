"""A reopened chat shows the steps the live one showed.

`GET /sessions/{id}/messages?tools=true` rebuilds them from the transcript. A
chat that lost its steps on reopening looks as if the agent had done nothing, so
the rebuilt events have to match the live ones, and other clients have to keep
getting the plain history they always got.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace
from typing import Any
from unittest import mock

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, message_to_dict

from yuyutsava.core.streaming import astream_agent_iter
from yuyutsava.daemon.web.routers import sessions as router


class _Transcript:
    def __init__(self, messages: list[Any]) -> None:
        self._rows = [
            SimpleNamespace(
                seq=i,
                type=m.type,
                created_ts=float(i),
                content=json.loads(json.dumps(message_to_dict(m))),
            )
            for i, m in enumerate(messages, 1)
        ]

    async def list_messages(self, thread_id: str) -> list[Any]:
        return self._rows


def _history(messages: list[Any], **options: Any) -> list[dict]:
    session = SimpleNamespace(thread_id="t1", origin="ui")
    store = SimpleNamespace(get=mock.AsyncMock(return_value=session))
    state = SimpleNamespace(voice_store=None, transcript_store=_Transcript(messages))
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    call = router.get_session_messages("s1", request, store=store, **options)
    return asyncio.run(asyncio.wait_for(call, 10))["messages"]


class _Scripted:
    def __init__(self, messages: list[Any]) -> None:
        self._messages = messages

    async def astream(self, inp: Any, config: Any = None, stream_mode: Any = None):
        for m in self._messages:
            yield ("updates", {"tools" if m.type == "tool" else "model": {"messages": [m]}})


async def _collect(messages: list[Any]) -> list[Any]:
    agent = _Scripted(messages)
    return [e async for e in astream_agent_iter(agent, "x", thread_id="t", keep_full_payloads=True)]


def _live_events(messages: list[Any]) -> list[dict]:
    """The events a live turn stores, the way the app's frame handlers keep them."""
    kept = []
    for ev in asyncio.run(_collect(messages)):
        if ev.kind == "tool_call":
            kept.append({"kind": ev.kind, **ev.data})
        elif ev.kind == "tool_result":
            kept.append({"kind": ev.kind, **ev.data})
    return kept


def _call(name: str, call_id: str, **args: Any) -> dict:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def _a_turn() -> list[Any]:
    return [
        AIMessage(
            id="a1", content="Reading it.", tool_calls=[_call("tr_read_file", "c1", path="a")]
        ),
        ToolMessage(id="t1", content="line one", tool_call_id="c1", name="tr_read_file"),
        AIMessage(id="a2", content="", tool_calls=[_call("tr_ls", "c2", path=".")]),
        ToolMessage(id="t2", content="nope", tool_call_id="c2", name="tr_ls", status="error"),
        AIMessage(id="a3", content="Done."),
    ]


class HistoryCarriesTheSteps(unittest.TestCase):
    def test_the_rebuilt_events_are_the_live_ones(self) -> None:
        turn = _a_turn()
        rebuilt = [e for m in _history(turn, tools=True) for e in m.get("events", [])]
        self.assertEqual(rebuilt, _live_events(turn))

    def test_a_reopened_chat_keeps_what_the_model_thought(self) -> None:
        thoughtful = AIMessage(
            content=[
                {"type": "thinking", "thinking": "Check the log"},
                {"type": "text", "text": "Ok"},
            ],
            usage_metadata={
                "input_tokens": 1,
                "output_tokens": 90,
                "total_tokens": 91,
                "output_token_details": {"reasoning": 80},
            },
            id="a1",
        )
        [row] = _history([thoughtful], tools=True)
        self.assertEqual(row["text"], "Ok")
        self.assertEqual(
            row["events"],
            [{"kind": "thinking", "text": "Check the log", "tokens": 80, "exact": True}],
        )

    def test_a_reply_of_only_thoughts_is_not_lost(self) -> None:
        turn = AIMessage(content=[{"type": "thinking", "thinking": "Hm"}], id="a1")
        [row] = _history([turn], tools=True)
        self.assertEqual(row["text"], "")
        self.assertEqual(row["events"][0]["kind"], "thinking")

    def test_other_clients_are_not_shown_thoughts(self) -> None:
        turn = AIMessage(
            content=[{"type": "thinking", "thinking": "Hm"}, {"type": "text", "text": "Ok"}],
            id="a1",
        )
        [row] = _history([turn])
        self.assertNotIn("events", row)

    def test_rows_stay_in_order_with_a_row_for_a_turn_of_tools_alone(self) -> None:
        rows = _history([HumanMessage(id="h", content="go"), *_a_turn()], tools=True)
        self.assertEqual(
            [(r["role"], r["text"]) for r in rows],
            [
                ("user", "go"),
                ("assistant", "Reading it."),
                ("assistant", ""),
                ("assistant", "Done."),
            ],
        )
        self.assertEqual([e["kind"] for e in rows[1]["events"]], ["tool_call", "tool_result"])
        self.assertTrue(rows[2]["events"][1]["error"])
        self.assertNotIn("events", rows[3])

    def test_long_text_is_cut_in_both_directions(self) -> None:
        huge = "x" * 9000
        rows = _history(
            [
                AIMessage(
                    id="a", content="", tool_calls=[_call("tr_write_file", "c", content=huge)]
                ),
                ToolMessage(id="t", content=huge, tool_call_id="c", name="tr_write_file"),
            ],
            tools=True,
        )
        call, result = rows[0]["events"]
        self.assertLess(len(call["args"]["content"]), 4100)
        self.assertLess(len(result["full"]), 4100)
        self.assertTrue(result["full"].endswith("[shortened]"))

    def test_a_structured_result_stays_readable_after_the_cut(self) -> None:
        body = json.dumps(
            {"status": "success", "result": {"content": "x" * 9000, "total_lines": 7}}
        )
        rows = _history(
            [
                AIMessage(id="a", content="", tool_calls=[_call("tr_read_file", "c", path="p")]),
                ToolMessage(id="t", content=body, tool_call_id="c", name="tr_read_file"),
            ],
            tools=True,
        )
        full = json.loads(rows[0]["events"][1]["full"])
        self.assertEqual(full["result"]["total_lines"], 7)
        self.assertLess(len(full["result"]["content"]), 4100)

    def test_other_clients_get_the_plain_history(self) -> None:
        rows = _history(_a_turn())
        self.assertEqual([r["text"] for r in rows], ["Reading it.", "Done."])
        self.assertFalse(any("events" in r for r in rows))


if __name__ == "__main__":
    unittest.main()
