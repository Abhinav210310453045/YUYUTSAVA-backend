"""What reaches a conversation while its agent works, or while nobody talks to it."""

from __future__ import annotations

import asyncio
import unittest

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from yuyutsava.policy.builtin.inbox import Arrival, Inbox, InboxPolicy
from yuyutsava.policy.types import Turn


def _said(text: str) -> Arrival:
    return Arrival(HumanMessage(text, id=text), said=True)


def _found(text: str, *, wakes: bool = True) -> Arrival:
    return Arrival(HumanMessage(text, id=text), wakes=wakes)


class TheInbox(unittest.IsolatedAsyncioTestCase):
    async def test_what_the_user_said_comes_last(self) -> None:
        inbox = Inbox()
        inbox.put("t", _said("stop that"))
        inbox.put("t", _found("result"))
        inbox.put("other", _said("elsewhere"))
        self.assertEqual([a.message.id for a in inbox.take("t")], ["result", "stop that"])
        self.assertEqual(inbox.take("t"), [])

    async def test_only_what_is_worth_a_turn_wakes_an_idle_agent(self) -> None:
        inbox = Inbox()
        inbox.put("t", _found("one of three", wakes=False))
        waiting = asyncio.create_task(inbox.worth_a_turn("t"))
        await asyncio.sleep(0.01)
        self.assertFalse(waiting.done())
        inbox.put("t", _found("the last one"))
        await asyncio.wait_for(waiting, 1)
        self.assertEqual(len(inbox.take("t")), 2, "the early one goes along")

    async def test_what_a_stopped_turn_did_not_save_is_heard_by_the_next(self) -> None:
        inbox = Inbox()
        for text in ("saved", "lost"):
            inbox.put("t", _said(text))
        inbox.take("t")
        inbox.settle("t", {"saved"})
        self.assertEqual([a.message.id for a in inbox.take("t")], ["lost"])

    async def test_what_nobody_heard_can_be_taken_back(self) -> None:
        inbox = Inbox()
        inbox.put("t", _said("never mind"))
        inbox.withdraw("t", lambda a: a.said)
        self.assertEqual(inbox.waiting("t"), [])
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(inbox.worth_a_turn("t"), 0.01)


class AtTheNextStep(unittest.IsolatedAsyncioTestCase):
    async def test_the_policy_hands_over_what_this_conversation_has(self) -> None:
        inbox = Inbox()
        inbox.put("t", _said("hello"))
        policy = InboxPolicy(inbox)
        self.assertIsNone(await policy.before_model(Turn(thread_id="another")))
        self.assertIsNone(await policy.before_model(Turn(thread_id="")))
        arrived = await policy.before_model(Turn(thread_id="t"))
        self.assertEqual([m.content for m in arrived.messages], ["hello"])

    async def test_a_real_graph_reads_it_between_two_steps_and_stops_nothing(self) -> None:
        from langchain.agents import create_agent
        from langgraph.checkpoint.memory import MemorySaver

        from yuyutsava.policy.adapter import LangChainPolicyAdapter

        inbox = Inbox()

        @tool
        async def work() -> str:
            """Do some work, while the user adds something."""
            inbox.put("t", _said("make it blue"))
            return "worked"

        class Model(GenericFakeChatModel):
            def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003, ANN202
                return self

        calls = [{"name": "work", "args": {}, "id": "c1"}]
        agent = create_agent(
            Model(messages=iter([AIMessage("", tool_calls=calls), AIMessage("Blue it is.")])),
            [work],
            middleware=[LangChainPolicyAdapter([InboxPolicy(inbox)])],
            checkpointer=MemorySaver(),
        )
        done = await agent.ainvoke(
            {"messages": [HumanMessage("paint it")]}, {"configurable": {"thread_id": "t"}}
        )
        self.assertEqual(
            [m.content for m in done["messages"]],
            ["paint it", "", "worked", "make it blue", "Blue it is."],
        )


if __name__ == "__main__":
    unittest.main()
