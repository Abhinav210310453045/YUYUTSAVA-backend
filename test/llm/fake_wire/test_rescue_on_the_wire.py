"""A turn whose model fails, carried through by its user: real SDKs, a real agent.

The local server refuses, breaks off or stalls. What is held to is what the user gets
(one whole turn, each step once) and what the providers got (nothing they'd refuse).

Run:  .venv/bin/python -m pytest test/llm/fake_wire
"""

from __future__ import annotations

import asyncio
import unittest
from collections.abc import Callable
from typing import Any
from unittest import mock

from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver

from test.llm.fake_wire.servers import BREAK_OFF
from test.llm.fake_wire.test_every_route import (
    ROUTES,
    TURN,
    Chooser,
    Models,
    Wired,
    ping,
    provider,
    shape,
)
from test.llm.fake_wire.test_failures_on_the_wire import BUSY, REFUSED
from yuyutsava.core.streaming import astream_agent_iter
from yuyutsava.llm import rescue, suggest
from yuyutsava.llm.desk import Answer, Do, model_desk
from yuyutsava.llm.discovery import Discovery
from yuyutsava.llm.failures import ModelGaveUp
from yuyutsava.llm.quirks import retrying
from yuyutsava.llm.switch import ModelSwitchMiddleware

#: Where each provider's requests go, in ``FakeWire.failures``' terms.
PATHS = {
    "vertex": "streamGenerateContent",
    "google": "streamGenerateContent",
    "anthropic": "/v1/messages",
    "openrouter": "/openrouter/",
    "ollama": "/ollama/",
}


class RescueOnTheWire(Wired):
    def setUp(self) -> None:
        super().setUp()
        for patched in (
            mock.patch.object(rescue, "wait_before", lambda _attempt, _trouble: 0.01),
            mock.patch.object(retrying, "_asleep", mock.AsyncMock()),
            mock.patch.object(suggest, "discover", lambda a: Discovery(a.provider, problem="")),
        ):
            patched.start()
            self.addCleanup(patched.stop)
        self.screen: list[dict[str, Any]] = []
        #: For each event of the turn: its kind, and whether a prompt was still up.
        self.open_at: list[tuple[str, bool]] = []
        self.user: Callable[[dict[str, Any]], Answer | None] = lambda _case: None

    def turn(self, route: str) -> list[Any]:
        """One turn that starts on *route*, watched by :attr:`user`."""
        models = Models(self.target_of)
        models.reference = ROUTES[route]
        built = self.target_of(ROUTES[route])
        self.chooser = Chooser(models)
        switch = ModelSwitchMiddleware(self.chooser, task="chat", built=built, temperature=0.1)
        agent = create_agent(
            models.pooled(built, temperature=0.1).model,
            [ping],
            middleware=[switch],
            checkpointer=InMemorySaver(),
        )
        desk = model_desk()

        async def tell(case: dict[str, Any]) -> None:
            self.screen.append(case)
            answer = self.user(case)
            if answer is not None:
                desk.answer("t", case["case"], answer)

        async def run() -> list[Any]:
            events = []
            with desk.attended("t", tell) as seat:
                async for event in astream_agent_iter(agent, "go", thread_id="t"):
                    events.append(event)
                    self.open_at.append((event.kind, seat.case is not None))
            return events

        return asyncio.run(run())

    def fail_after(self, route: str, good: int, script: list[Any]) -> None:
        """*route* answers *good* requests, then fails as *script* says."""
        self.wire.failures = {PATHS[provider(route)]: [None] * good + script}

    def test_a_hiccup_is_never_shown(self) -> None:
        for route in ROUTES:
            with self.subTest(route=route):
                self.fail_after(route, 0, [BUSY[provider(route)]])
                self.assertEqual(shape(self.turn(route)), TURN)
                self.assertEqual(self.screen, [])

    def test_a_busy_spell_is_shown_and_then_the_answer_arrives(self) -> None:
        for route in ROUTES:
            with self.subTest(route=route):
                self.screen.clear()
                self.wire.seen.clear()
                self.fail_after(route, 0, [BUSY[provider(route)]] * 4)
                self.assertEqual(shape(self.turn(route)), TURN)
                self.assertEqual(self.screen[-1]["outcome"], "answered")
                self.assertEqual(len(self.wire.seen), 6)
                # The words come after the prompt has gone, never around it.
                self.assertEqual({up for _kind, up in self.open_at}, {False})

    def test_another_model_picks_up_in_the_middle_of_a_tool_loop(self) -> None:
        """The first call asked for a tool, the second is refused, and another provider has
        to carry on from a tool result whose thinking it never wrote."""
        for start in ROUTES:
            for to in ROUTES:
                if provider(to) == provider(start):
                    continue
                if PATHS[provider(start)] == PATHS[provider(to)]:
                    continue  # one server path for both: nothing to tell them apart by
                with self.subTest(start=start, to=to):
                    self.screen.clear()
                    self.wire.seen.clear()
                    self.fail_after(start, 1, [REFUSED[provider(start)]] * 9)
                    self.user = lambda case, to=to: (
                        Answer(Do.USE, ROUTES[to]) if case["state"] == "asking" else None
                    )
                    events = self.turn(start)
                    self.assertEqual([e.kind for e in events].count("tool_call"), 1)
                    self.assertIn("ANSWER", events[-1].data["text"])
                    self.assertEqual(len(self.wire.seen), 3)
                    self.assertEqual(self.chooser.remembered, [ROUTES[to]])
                    last = self.wire.seen[-1][1]
                    self.assertNotIn("thinking", last)
                    self.assertIn("pong", str(last))

    def test_an_answer_that_broke_off_is_cleared_and_written_again(self) -> None:
        """Without a word the first time, like any hiccup. The user is asked the second."""
        for route in ROUTES:
            for breaks in (1, 2):
                with self.subTest(route=route, breaks=breaks):
                    self.screen.clear()
                    # Past the tool call, so the reply that breaks is the one with words.
                    self.fail_after(route, 1, [BREAK_OFF] * breaks)
                    events = self.turn(route)
                    kinds = [event.kind for event in events]
                    self.assertEqual(kinds.count("restart"), breaks, kinds)
                    last = len(kinds) - kinds[::-1].index("restart")
                    said = "".join(e.data["text"] for e in events[last:] if e.kind == "token")
                    self.assertEqual(said, events[-1].data["text"])
                    outcomes = [case["outcome"] for case in self.screen[-1:]]
                    self.assertEqual(outcomes, ["answered"] if breaks == 2 else [])

    def test_stop_ends_the_turn(self) -> None:
        self.fail_after("anthropic", 0, [BUSY["anthropic"]] * 99)
        self.user = lambda case: Answer(Do.STOP) if case["state"] == "asking" else None
        with self.assertRaises(ModelGaveUp):
            self.turn("anthropic")

    def test_with_nobody_watching_it_waits_by_itself(self) -> None:
        self.fail_after("anthropic", 0, [BUSY["anthropic"]] * 5)
        with mock.patch.object(model_desk(), "seat", lambda _thread: None):
            self.assertEqual(shape(self.turn("anthropic")), TURN)
        self.assertEqual(self.screen, [])


if __name__ == "__main__":
    unittest.main()
