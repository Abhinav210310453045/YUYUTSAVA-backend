"""One reader for every provider's thinking, and what goes back to each.

Each shape here is what that SDK's real parser produced in an offline probe. The
reply path stays as it was: ``flatten_content`` must never return any of it.
"""

from __future__ import annotations

import asyncio
import json
import unittest

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.types import Command
from pydantic import SecretStr

from yuyutsava.async_subagents.check_guard_policy import CheckAsyncTaskGuardPolicy
from yuyutsava.context.compaction import thinking_reported
from yuyutsava.context.tokens import approx_tokens, without_thinking
from yuyutsava.llm.quirks.gemini_parts import normalize_messages, renders_parts
from yuyutsava.llm.quirks.history_portable import portable
from yuyutsava.llm.quirks.openai_reasoning import echoed, reasoning_safe
from yuyutsava.policy.types import ToolCall
from yuyutsava.text import HOST_REASONING, flatten_content, thinking_count, thinking_text

_SHAPES = {
    "gemini": [{"type": "thinking", "thinking": "I think"}],
    "claude": [{"type": "thinking", "thinking": "I think", "signature": "S", "index": 0}],
    "standard": [{"type": "reasoning", "reasoning": "I think"}],
    "bedrock": [{"type": "reasoning_content", "reasoning_content": {"text": "I think"}}],
    "mistral": [{"type": "thinking", "thinking": [{"type": "text", "text": "I think"}]}],
    "responses": [{"type": "reasoning", "summary": [{"type": "summary_text", "text": "I think"}]}],
}


class EveryShape(unittest.TestCase):
    def test_reads_as_the_same_text(self) -> None:
        for provider, content in _SHAPES.items():
            with self.subTest(provider=provider):
                self.assertEqual(thinking_text(content), "I think")

    def test_never_reaches_the_reply(self) -> None:
        for provider, content in _SHAPES.items():
            with self.subTest(provider=provider):
                self.assertEqual(flatten_content([*content, {"type": "text", "text": "Hi"}]), "Hi")

    def test_a_host_field_reads_the_same(self) -> None:
        for field in ("reasoning", "reasoning_content", "thinking"):
            with self.subTest(field=field):
                kwargs = {HOST_REASONING: [{field: "I think"}]}
                self.assertEqual(thinking_text("", kwargs), "I think")

    def test_details_are_read_when_they_are_all_there_is(self) -> None:
        details = [{"type": "reasoning.text", "text": "I think"}]
        kwargs = {HOST_REASONING: [{"reasoning_details": details}]}
        self.assertEqual(thinking_text("", kwargs), "I think")

    def test_a_host_sending_both_is_not_read_twice(self) -> None:
        delta = {"reasoning": "I think", "reasoning_details": [{"text": "I think"}]}
        self.assertEqual(thinking_text("", {HOST_REASONING: [delta]}), "I think")

    def test_a_signature_or_encrypted_block_has_no_text(self) -> None:
        self.assertEqual(thinking_text([{"type": "redacted_thinking", "data": "D"}]), "")
        self.assertEqual(thinking_text([{"type": "thinking", "signature": "S"}]), "")

    def test_plain_text_has_no_thinking(self) -> None:
        self.assertEqual(thinking_text("hello"), "")

    def test_streamed_gemini_fragments_join_up(self) -> None:
        one = AIMessageChunk(content=[{"type": "thinking", "thinking": "I "}])
        two = AIMessageChunk(content=[{"type": "thinking", "thinking": "think"}])
        self.assertEqual(thinking_text((one + two).content), "I think")


def _model(echo: tuple[str, ...] = ()) -> ChatOpenAI:
    return reasoning_safe(ChatOpenAI, echo)(
        api_key=SecretStr("x"), base_url="http://127.0.0.1:9/v1", model="m"
    )


def _chunk(model: ChatOpenAI, **delta) -> AIMessageChunk:
    raw = {
        "id": "c",
        "object": "chat.completion.chunk",
        "model": "m",
        "created": 1,
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", "content": "", **delta},
                "finish_reason": None,
            }
        ],
    }
    return model._convert_chunk_to_generation_chunk(raw, AIMessageChunk, None).message


class AHostsReasoning(unittest.TestCase):
    def test_every_field_is_kept_while_streaming(self) -> None:
        model = _model()
        for field in ("reasoning", "reasoning_content"):
            with self.subTest(field=field):
                self.assertEqual(
                    thinking_text("", _chunk(model, **{field: "hi"}).additional_kwargs), "hi"
                )

    def test_it_is_kept_without_streaming(self) -> None:
        response = {
            "id": "c",
            "object": "chat.completion",
            "model": "m",
            "created": 1,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "hi", "reasoning": "I think"},
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
        }
        message = _model()._create_chat_result(response).generations[0].message
        self.assertEqual(thinking_text("", message.additional_kwargs), "I think")

    def test_merged_chunks_are_not_corrupted(self) -> None:
        """LangChain's merge concatenates ``format`` and raises on mixed ``reasoning``."""
        model = _model()
        base = {"type": "reasoning.text", "format": "anthropic-claude-v1", "index": 0, "id": "r1"}
        merged = (
            _chunk(model, reasoning_details=[{**base, "text": "I "}])
            + _chunk(model, reasoning_details=[{**base, "text": "think"}])
            + _chunk(model, reasoning_details=[{**base, "signature": "SI"}])
            + _chunk(model, reasoning_details=[{**base, "signature": "G"}])
            + _chunk(model, reasoning="also text")
        )
        details = echoed(merged.additional_kwargs[HOST_REASONING], ("reasoning_details",))
        self.assertEqual(
            details["reasoning_details"],
            [{**base, "text": "I think", "signature": "SIG"}],
        )

    def test_blocks_of_different_types_stay_apart(self) -> None:
        deltas = [
            {"reasoning_details": [{"type": "reasoning.summary", "summary": "s", "index": 0}]},
            {"reasoning_details": [{"type": "reasoning.encrypted", "data": "d", "index": 0}]},
        ]
        self.assertEqual(len(echoed(deltas, ("reasoning_details",))["reasoning_details"]), 2)


def _replayed(echo: tuple[str, ...]) -> dict:
    model = _model(echo)
    deltas = [{"reasoning_details": [{"type": "reasoning.text", "text": "T"}], "reasoning": "T"}]
    turn = AIMessage(content="ok", additional_kwargs={HOST_REASONING: deltas})
    return model._get_request_payload([HumanMessage("q"), turn, HumanMessage("n")])["messages"][1]


class WhatGoesBack(unittest.TestCase):
    def test_only_what_the_map_allows(self) -> None:
        sent = _replayed(("reasoning_details",))
        self.assertEqual(sent["reasoning_details"], [{"type": "reasoning.text", "text": "T"}])
        self.assertNotIn("reasoning", sent)

    def test_nothing_by_default(self) -> None:
        sent = _replayed(())
        self.assertNotIn("reasoning_details", sent)
        self.assertNotIn("reasoning", sent)
        self.assertNotIn(HOST_REASONING, str(sent))

    def test_it_never_crosses_to_another_model(self) -> None:
        turn = AIMessage(content="ok", additional_kwargs={HOST_REASONING: [{"reasoning": "T"}]})
        self.assertEqual(portable(turn).additional_kwargs, {})

    def test_the_responses_api_is_left_alone(self) -> None:
        model = reasoning_safe(ChatOpenAI, ("reasoning_details",))(
            api_key=SecretStr("x"), model="gpt-5.5", use_responses_api=True
        )
        self.assertNotIn("messages", model._get_request_payload([HumanMessage("q")]))


class ThoughtsToGemini(unittest.TestCase):
    def test_thought_text_does_not_go_back(self) -> None:
        turn = AIMessage(
            content=[{"type": "thinking", "thinking": "T"}, {"type": "text", "text": "ok"}]
        )
        [sent] = normalize_messages([turn])
        self.assertEqual(sent.content, [{"type": "text", "text": "ok"}])

    def test_a_thought_with_a_signature_stays(self) -> None:
        block = {"type": "thinking", "thinking": "T", "signature": "S"}
        [sent] = normalize_messages([AIMessage(content=[block])])
        self.assertEqual(sent.content, [block])

    def test_a_signature_on_text_stays(self) -> None:
        block = {"type": "text", "text": "ok", "extras": {"signature": "S"}}
        [sent] = normalize_messages([AIMessage(content=[block])])
        self.assertEqual(sent.content, [block])

    def test_the_signature_on_a_tool_call_stays(self) -> None:
        signatures = {"__gemini_function_call_thought_signatures__": {"1": "S"}}
        turn = AIMessage(
            content=[{"type": "thinking", "thinking": "T"}],
            additional_kwargs=signatures,
            tool_calls=[{"name": "t", "args": {}, "id": "1"}],
        )
        [sent] = normalize_messages([turn])
        self.assertEqual(sent.additional_kwargs, signatures)
        self.assertEqual(sent.tool_calls, turn.tool_calls)

    def test_a_reply_that_was_only_thoughts_is_empty(self) -> None:
        turn = AIMessage(content=[{"type": "thinking", "thinking": "T"}])
        self.assertEqual(normalize_messages([HumanMessage("q"), turn]), [HumanMessage("q")])

    def test_the_checkpointed_message_is_not_changed(self) -> None:
        content = [{"type": "thinking", "thinking": "T"}, {"type": "text", "text": "ok"}]
        turn = AIMessage(content=list(content))
        normalize_messages([turn])
        self.assertEqual(turn.content, content)
        self.assertTrue(renders_parts(turn))


class AnEstimate(unittest.TestCase):
    def _thought(self, chars: int, **usage: int) -> AIMessage:
        block = {"type": "thinking", "thinking": "x" * chars}
        return AIMessage(content=[block], usage_metadata=usage or None)

    def test_never_passes_what_the_reply_really_cost(self) -> None:
        usage = {"input_tokens": 9, "output_tokens": 212, "total_tokens": 221}
        self.assertEqual(thinking_count(self._thought(936, **usage)), (212, False))

    def test_stands_when_the_provider_gave_no_total(self) -> None:
        self.assertEqual(thinking_count(self._thought(936)), (234, False))


class CountingContext(unittest.TestCase):
    def test_thoughts_and_signatures_are_not_counted(self) -> None:
        plain = AIMessage(content=[{"type": "text", "text": "ok"}])
        thoughtful = AIMessage(
            content=[
                {"type": "thinking", "thinking": "x" * 60_000, "signature": "y" * 4_000},
                {"type": "text", "text": "ok"},
            ]
        )
        self.assertEqual(approx_tokens([thoughtful]), approx_tokens([plain]))

    def test_without_thinking_leaves_the_message_alone(self) -> None:
        turn = AIMessage(content=[{"type": "thinking", "thinking": "T"}])
        without_thinking([turn])
        self.assertEqual(len(turn.content), 1)


class ABackgroundTasksThoughts(unittest.TestCase):
    """deepagents returns a task's last message as written, thinking included."""

    def _checked(self, result: object) -> dict:
        policy = CheckAsyncTaskGuardPolicy()
        call = ToolCall(
            name="check_async_task",
            args={"task_id": "t1"},
            id="c1",
            resolved_tool="check_async_task",
        )
        body = json.dumps({"status": "success", "task_id": "t1", "result": result})
        command = Command(update={"messages": [ToolMessage(body, tool_call_id="c1")]})
        checked = asyncio.run(policy.after_tool(call, command))
        return json.loads(checked.update["messages"][0].content)

    def test_do_not_reach_the_agent_that_started_it(self) -> None:
        result = [
            {"type": "thinking", "thinking": "SECRET", "signature": "SIG"},
            {"type": "text", "text": "Found 3 files."},
        ]
        self.assertEqual(self._checked(result)["result"], "Found 3 files.")

    def test_a_plain_result_is_left_as_it_was(self) -> None:
        self.assertEqual(self._checked("Found 3 files.")["result"], "Found 3 files.")


class CompactionAndThinking(unittest.TestCase):
    def _reply(self, reasoning: int | None) -> AIMessage:
        details = {"reasoning": reasoning} if reasoning else {}
        return AIMessage(
            content="ok",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 50,
                "total_tokens": 150,
                "output_token_details": details,
            },
        )

    def test_the_thinking_in_a_reported_total_is_found(self) -> None:
        self.assertEqual(thinking_reported([HumanMessage("q"), self._reply(40)]), 40)

    def test_a_reply_with_none_reports_none(self) -> None:
        self.assertEqual(thinking_reported([self._reply(None)]), 0)
        self.assertEqual(thinking_reported([HumanMessage("q")]), 0)


if __name__ == "__main__":
    unittest.main()
