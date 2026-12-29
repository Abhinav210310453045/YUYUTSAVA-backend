"""An empty reply is described before the repair removes it.

`R-BUG-23`. The empty replies that wedged the user's conversations could only be
guessed at: ``finish_reason`` was logged nowhere, and the repair deleted the empty
message from the checkpoint. Now the reply is read first and one line says why it
was empty: a reply past the model's limit (MAX_TOKENS) reads differently from a
safety stop or a genuine STOP with nothing to say.

And what it says must be true. On 2026-10-31 every failure said the model "used
its whole output budget thinking", when it was writing a large artifact: a tool
call the limit cuts off is discarded whole and its tokens are not reported, so
the reply showed 164 to 376 thinking tokens against a cap of 16,384.
"""

from __future__ import annotations

import asyncio
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from yuyutsava.conversation.recovery import (
    CUT_OFF_NUDGE,
    NUDGE,
    EmptyReply,
    describe_empty_reply,
    recover_empty_turn,
)
from yuyutsava.conversation.repair import diagnose, stop_reason_of


def _empty(finish: object, *, out: int = 0, thinking: int = 4096, inp: int = 97255) -> AIMessage:
    return AIMessage(
        content="",
        id="ai-empty",
        response_metadata={"finish_reason": finish},
        usage_metadata={
            "input_tokens": inp,
            "output_tokens": out,
            "total_tokens": inp + out,
            "output_token_details": {"reasoning": thinking},
        },
    )


def _history(last: AIMessage) -> list:
    return [
        HumanMessage(content="plan my week", id="h1"),
        AIMessage(
            content="",
            id="ai-call",
            tool_calls=[{"id": "c1", "name": "tr_read_file", "args": {}, "type": "tool_call"}],
        ),
        ToolMessage(id="t1", tool_call_id="c1", name="tr_read_file", content="x" * 500),
        last,
    ]


class DescribingAnEmptyReply(unittest.TestCase):
    def test_the_finish_reason_and_the_token_split_are_read(self) -> None:
        facts = describe_empty_reply(_history(_empty("MAX_TOKENS")))
        self.assertEqual(
            facts,
            EmptyReply(
                finish_reason="MAX_TOKENS",
                input_tokens=97255,
                output_tokens=0,
                thinking_tokens=4096,
            ),
        )
        self.assertTrue(facts.ran_out_of_room)
        self.assertIn("MAX_TOKENS", facts.describe())
        self.assertIn("4,096 thinking", facts.describe())

    def test_sdk_spellings_of_the_reason_are_normalised(self) -> None:
        for raw in (
            "FinishReason.MAX_TOKENS",
            "max_tokens",
            "length",
            # A streamed reply: Vertex's chunk reasons, merged by concatenation.
            "FINISH_REASON_UNSPECIFIEDFINISH_REASON_UNSPECIFIEDMAX_TOKENS",
        ):
            with self.subTest(raw=raw):
                self.assertTrue(describe_empty_reply(_history(_empty(raw))).ran_out_of_room)
        self.assertFalse(describe_empty_reply(_history(_empty("STOP"))).ran_out_of_room)

    def test_a_reply_that_said_something_is_not_described(self) -> None:
        said = AIMessage(content="done", id="ai-ok")
        self.assertIsNone(describe_empty_reply(_history(said)))

    def test_missing_metadata_reads_as_unknown_not_an_error(self) -> None:
        facts = describe_empty_reply(_history(AIMessage(content="", id="ai-bare")))
        self.assertEqual(facts.finish_reason, "")
        self.assertFalse(facts.ran_out_of_room)


class _Agent:
    def __init__(self, messages: list) -> None:
        self.messages = messages

    async def aget_state(self, config):
        return type("S", (), {"values": {"messages": list(self.messages)}})()

    async def aupdate_state(self, config, values, as_node=None):
        return None


class TheRecoveryLogsIt(unittest.TestCase):
    def test_one_warning_line_names_the_cause_before_any_repair(self) -> None:
        async def drive(task, resume):
            return "answered", 1

        with self.assertLogs("yuyutsava.conversation.recovery", "WARNING") as logs:
            asyncio.run(
                recover_empty_turn(
                    _Agent(_history(_empty("MAX_TOKENS"))), "t1", lambda e: None, drive
                )
            )
        line = next(r for r in logs.output if "empty reply" in r)
        self.assertIn("thread=t1", line)
        self.assertIn("MAX_TOKENS", line)


class EveryProviderSaysItsOwnWay(unittest.TestCase):
    def test_all_of_them_read_as_out_of_room(self) -> None:
        for metadata in (
            {"finish_reason": "MAX_TOKENS"},  # Gemini
            {"finish_reason": "length"},  # OpenAI-compatible
            {"stop_reason": "max_tokens"},  # Claude
            {"stopReason": "max_tokens"},  # Bedrock
            {"incomplete_details": {"reason": "max_output_tokens"}},  # the Responses API
        ):
            with self.subTest(metadata=metadata):
                reply = AIMessage(content="", id="ai-empty", response_metadata=metadata)
                self.assertTrue(describe_empty_reply(_history(reply)).ran_out_of_room)

    def test_a_tool_call_the_limit_cut_off_counts_as_empty(self) -> None:
        cut = AIMessage(
            content="",
            id="ai-cut",
            response_metadata={"stop_reason": "max_tokens"},
            invalid_tool_calls=[
                {"name": "artifact_create", "args": '{"a', "id": "c1", "error": ""}
            ],
        )
        self.assertIn("ai-cut", diagnose(_history(cut)).empty_assistant)

    def test_a_malformed_call_the_limit_did_not_cut_is_kept(self) -> None:
        malformed = AIMessage(
            content="",
            id="ai-bad",
            response_metadata={"stop_reason": "tool_use"},
            invalid_tool_calls=[{"name": "t", "args": "{", "id": "c1", "error": ""}],
        )
        self.assertEqual(stop_reason_of(malformed), "TOOL_USE")
        self.assertNotIn("ai-bad", diagnose(_history(malformed)).empty_assistant)


class _Ladder:
    """Runs recovery on *reply*: records each retry's input and every notice."""

    def __init__(self, reply: AIMessage, *answers: str) -> None:
        self.inputs: list[object] = []
        self.notices: list[str] = []
        self._answers = list(answers)
        self.result = asyncio.run(
            recover_empty_turn(_Agent(_history(reply)), "t1", self._heard, self._drive)
        )

    def _heard(self, event) -> None:
        self.notices.append(event.data["text"])

    async def _drive(self, task, resume):
        self.inputs.append(task)
        return (self._answers.pop(0) if self._answers else ""), 1


class AReplyPastTheLimit(unittest.TestCase):
    def test_is_not_run_again_unchanged(self) -> None:
        """Seven identical re-runs is what the 2026-10-31 failure was."""
        ladder = _Ladder(_empty("MAX_TOKENS", thinking=179))
        self.assertEqual(len(ladder.inputs), 1)
        self.assertEqual(ladder.inputs[0].content, CUT_OFF_NUDGE)

    def test_a_small_thinking_count_is_not_blamed_on_thinking(self) -> None:
        for text in _Ladder(_empty("MAX_TOKENS", thinking=179)).notices:
            self.assertNotIn("thinking", text)
            self.assertNotIn("budget", text)

    def test_a_long_think_is(self) -> None:
        ladder = _Ladder(_empty("MAX_TOKENS", thinking=15_731), "answered")
        self.assertIn("while thinking", ladder.notices[0])

    def test_it_says_what_happened_and_what_happens_next(self) -> None:
        ladder = _Ladder(_empty("MAX_TOKENS", thinking=179), "answered")
        self.assertEqual(ladder.result[0], "answered")
        self.assertIn("smaller pieces", ladder.notices[0])
        self.assertEqual(len(ladder.notices), 1)

    def test_giving_up_tells_the_truth_once(self) -> None:
        ladder = _Ladder(_empty("MAX_TOKENS", thinking=179))
        self.assertEqual(ladder.result[0], "")
        self.assertIn("too long", ladder.notices[-1])
        self.assertNotIn("budget", ladder.notices[-1])


class ANothingReply(unittest.TestCase):
    def test_still_climbs_the_whole_ladder(self) -> None:
        ladder = _Ladder(_empty("STOP"))
        self.assertEqual(len(ladder.inputs), 2)
        self.assertIsNone(ladder.inputs[0])
        self.assertEqual(ladder.inputs[1].content, NUDGE)


if __name__ == "__main__":
    unittest.main()
