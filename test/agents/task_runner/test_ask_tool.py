"""What ``tr_ask_user`` hands the surfaces, however the agent wrote the question.

The app draws ``questions``. Everything older reads ``question`` and ``options``,
so those must keep describing the first question whichever form was used.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from yuyutsava.agents.task_runner.agent import TaskRunnerAgent
from yuyutsava.agents.task_runner.tools import bind_tools
from yuyutsava.models.interrupts import AskQuestion, UserQuestionInterrupt
from yuyutsava.policy.builtin.tool_filter import should_suppress
from yuyutsava.policy.interrupt_format import (
    body_for_interrupt,
    options_for_interrupt,
    title_for_interrupt,
)


async def _ask(**args: Any) -> tuple[dict | None, str]:
    """Run the tool; the payload it raised, and what it returned."""
    raised: list[dict] = []

    def answer(payload: dict) -> str:
        raised.append(payload)
        return "Postgres"

    with tempfile.TemporaryDirectory() as tmp:
        tools = bind_tools(TaskRunnerAgent(Path(tmp).resolve()), agent_name="agent")
        tool = next(t for t in tools if t.name == "tr_ask_user")
        with patch("yuyutsava.agents.task_runner.tools.ask.interrupt", answer):
            out = await tool.ainvoke(args)
    return (raised[0] if raised else None), out


class TheToolAsks(unittest.IsolatedAsyncioTestCase):
    async def test_the_simple_form_still_works(self) -> None:
        payload, out = await _ask(question="Which one?", options=["A", "B"])
        assert payload is not None
        self.assertEqual(payload["question"], "Which one?")
        self.assertEqual(payload["options"], ["A", "B"])
        self.assertEqual(
            [o["label"] for o in payload["questions"][0]["options"]],
            ["A", "B"],
        )
        self.assertEqual(json.loads(out)["result"]["response"], "Postgres")

    async def test_the_full_form_describes_its_options(self) -> None:
        payload, _ = await _ask(
            questions=[
                {
                    "question": "Which database?",
                    "header": "Database",
                    "options": [{"label": "SQLite", "description": "Nothing to install"}],
                    "multi_select": True,
                },
                {"question": "Which port?"},
            ]
        )
        assert payload is not None
        self.assertEqual(payload["question"], "Which database?")
        self.assertEqual(payload["options"], ["SQLite"])
        first, second = payload["questions"]
        self.assertTrue(first["multi_select"])
        self.assertEqual(first["options"][0]["description"], "Nothing to install")
        self.assertEqual(second["options"], [])

    async def test_plain_labels_are_accepted_in_the_full_form(self) -> None:
        payload, _ = await _ask(questions=[{"question": "Pick", "options": ["A"]}])
        assert payload is not None
        self.assertEqual(payload["questions"][0]["options"][0]["label"], "A")

    async def test_asking_nothing_is_refused_without_stopping_the_turn(self) -> None:
        payload, out = await _ask()
        self.assertIsNone(payload)
        self.assertEqual(json.loads(out)["status"], "error")

    async def test_the_payload_reads_back_as_the_typed_interrupt(self) -> None:
        payload, _ = await _ask(question="Which one?", options=["A"])
        assert payload is not None
        iv = UserQuestionInterrupt.model_validate(payload)
        self.assertEqual(iv.questions[0].options[0].label, "A")


class PlainTextSurfaces(unittest.TestCase):
    def _iv(self, *questions: dict) -> dict:
        asked = [AskQuestion.model_validate(q).model_dump() for q in questions]
        first = asked[0]
        return {
            "type": "user_question",
            "question": first["question"],
            "options": [o["label"] for o in first["options"]],
            "questions": asked,
        }

    def test_the_title_no_longer_says_subagent(self) -> None:
        self.assertEqual(title_for_interrupt({"type": "user_question"}), "A question for you")

    def test_one_plain_question_reads_as_itself(self) -> None:
        iv = self._iv({"question": "Which one?", "options": ["A", "B"]})
        self.assertEqual(body_for_interrupt(iv), "Which one?")
        self.assertEqual(options_for_interrupt(iv), ["A", "B"])

    def test_descriptions_reach_a_text_surface(self) -> None:
        iv = self._iv(
            {"question": "Which?", "options": [{"label": "A", "description": "The first"}]}
        )
        self.assertEqual(body_for_interrupt(iv), "Which?\n   - A: The first")

    def test_several_questions_take_a_typed_reply(self) -> None:
        iv = self._iv({"question": "One?", "options": ["A"]}, {"question": "Two?"})
        self.assertEqual(body_for_interrupt(iv), "1. One?\n\n2. Two?")
        self.assertEqual(options_for_interrupt(iv), [])

    def test_an_ask_from_before_this_change_still_reads(self) -> None:
        old = {"type": "user_question", "question": "Old?", "options": ["Yes"]}
        self.assertEqual(body_for_interrupt(old), "Old?")
        self.assertEqual(options_for_interrupt(old), ["Yes"])
        self.assertEqual(UserQuestionInterrupt.model_validate(old).questions, [])


class TheModelCanSeeIt(unittest.TestCase):
    def test_the_tool_is_never_hidden_behind_discovery(self) -> None:
        self.assertFalse(should_suppress("tr_ask_user"))
        self.assertTrue(should_suppress("tr_read_file"))


if __name__ == "__main__":
    unittest.main()
