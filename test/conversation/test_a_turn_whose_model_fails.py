"""A conversation's turn when its model gives up: stopped by the user, or failed.

``run_turn`` over a graph that raises what the model layer raises.
"""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from yuyutsava.conversation.recovery import MODEL_STOPPED, NEW_CHAT, RETRY
from yuyutsava.conversation.service import ConversationService
from yuyutsava.llm.desk import model_desk
from yuyutsava.llm.failures import ModelGaveUp, Words

THREAD = "t-fails"


class AModelThatGivesUp(unittest.TestCase):
    def setUp(self) -> None:
        self.events: list[Any] = []
        self.watched: list[bool] = []

    def turn(self, *, attended: bool = True) -> str:
        async def stream(*_args: Any, **_kwargs: Any) -> Any:
            self.watched.append(model_desk().seat(THREAD) is not None)
            raise ModelGaveUp(Words("Gemini 4 Hydrogen is busy", "It is popular."))
            yield

        convo = ConversationService(
            store=None,
            session=SimpleNamespace(id="s1", thread_id=THREAD),
            workspace=Path("."),
            bundle=SimpleNamespace(agent=object()),
            bookkeep=False,
        )
        with mock.patch("yuyutsava.conversation.service.astream_agent_iter", stream):
            return asyncio.run(convo.run_turn("hi", on_event=self.events.append, attended=attended))

    def test_stopped_by_its_user_says_where_that_leaves_them(self) -> None:
        self.assertEqual(self.turn(), "")
        said = self.events[-1]
        self.assertEqual((said.kind, said.data["code"]), ("notice", MODEL_STOPPED))
        self.assertEqual(
            said.data["text"],
            "Stopped. Gemini 4 Hydrogen is busy. Your message is still in this conversation.",
        )
        self.assertEqual([a["id"] for a in said.data["actions"]], [RETRY.id, NEW_CHAT.id])

    def test_is_watched_only_when_someone_can_answer(self) -> None:
        self.turn()
        self.turn(attended=False)
        self.assertEqual(self.watched, [True, False])
        self.assertIsNone(model_desk().seat(THREAD), "and nobody is left at the desk")


if __name__ == "__main__":
    unittest.main()
