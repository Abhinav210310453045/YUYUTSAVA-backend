"""One turn through every route, and one chat that moves between them.

Each model thinks, calls a tool, thinks again and answers, through its real SDK and
``astream_agent_iter``, against a local server (``servers.py``). Nothing is billed.

The promise being held: changing provider changes nothing but a row in the thinking
map. The same events come out on all of them, each provider gets back what it needs
to carry on, and what one wrote never reaches another.

Run:  .venv/bin/python -m pytest test/llm/fake_wire
"""

from __future__ import annotations

import asyncio
import json
import os
import unittest
from typing import Any
from unittest import mock

from langchain.agents import create_agent
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from test.llm.fake_wire.servers import USAGE, FakeWire
from yuyutsava.core.streaming import astream_agent_iter
from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.config.secrets import Secret
from yuyutsava.llm.factory import chat_model, model_handle
from yuyutsava.llm.switch import ModelSwitchMiddleware
from yuyutsava.llm.target import target_for
from yuyutsava.llm.thinking import ThinkingLevel

ROUTES = {
    "vertex": "vertex/gemini-3.5-flash",
    "google": "google/gemini-3.5-flash",
    "vertex, Gemini 4": "vertex/gemini-4-hydrogen",
    "google, Gemini 4": "google/gemini-4-hydrogen",
    "anthropic": "anthropic/claude-sonnet-4-6",
    "openrouter": "openrouter/anthropic/claude-sonnet-4-6",
    "ollama": "ollama/qwen3:4b",
}

#: The turn every route must produce, with repeats of one kind folded together. A thought
#: is done before the tool call it led to, because the call closes the reply's bubble, and
#: after the words of a last reply, because the count only comes when the call ends.
TURN = [
    "thinking",
    "thinking_done",
    "tool_call",
    "tool_result",
    "thinking",
    "token",
    "thinking_done",
    "final",
]
SHOWN = set(TURN)


def _config(url: str) -> Any:
    return load_text(
        f"""
version = 1
[defaults]
model = "vertex/gemini-3.5-flash"
[providers.vertex]
type = "vertex"
project = "p"
location = "global"
auth = {{ method = "access_token", token = "secret:k" }}
[providers.google]
type = "google"
auth = {{ method = "api_key", key = "secret:k" }}
[providers.anthropic]
type = "anthropic"
auth = {{ method = "api_key", key = "secret:k" }}
[providers.openrouter]
type = "openrouter"
base_url = "{url}/openrouter/v1"
auth = {{ method = "api_key", key = "secret:k" }}
[providers.ollama]
type = "ollama"
base_url = "{url}/ollama"
"""
    )


@tool
def ping() -> str:
    """Answer pong."""
    return "pong"


def provider(route: str) -> str:
    """The provider a route goes through."""
    return ROUTES[route].partition("/")[0]


def shape(events: list[Any]) -> list[str]:
    kinds = [event.kind for event in events if event.kind in SHOWN]
    return [kind for i, kind in enumerate(kinds) if i == 0 or kinds[i - 1] != kind]


class Models:
    """Real models for real targets, built the way ``TaskModels`` builds them."""

    generation = 1

    def __init__(self, target_of: Any) -> None:
        self.target_of = target_of
        self.reference = ""
        self.pool: dict[Any, Any] = {}

    def target(self, _task: str) -> Any:
        return self.target_of(self.reference)

    def resolve(self, reference: str) -> Any:
        return self.target_of(reference)

    def references(self) -> list[str]:
        return [self.reference]

    def accesses(self) -> list[Any]:
        return []

    def window(self, target: Any) -> int:
        return self.pooled(target, temperature=0.1).context_window

    def pooled(self, target: Any, *, temperature: float, thinking: Any = None, plain: bool = False):
        key = (target.reference, thinking, plain)
        if key not in self.pool:
            self.pool[key] = model_handle(
                target, temperature=temperature, thinking=thinking, plain=plain
            )
        return self.pool[key]


class Chooser:
    """The chat's model and level, as ``ModelChooser`` would read them from the session."""

    def __init__(self, models: Models) -> None:
        self.models = models
        self.remembered: list[str] = []

    async def choose(self, _thread_id: str, _task: str) -> Any:
        return self.models.target("chat")

    async def thinking(self, _thread_id: str, _task: str, _target: Any) -> ThinkingLevel:
        return ThinkingLevel.MEDIUM

    async def remember(self, _thread_id: str, _task: str, reference: str) -> None:
        self.remembered.append(reference)


class Wired(unittest.TestCase):
    def setUp(self) -> None:
        self.wire = FakeWire()
        self.addCleanup(self.wire.close)
        endpoints = {
            "GOOGLE_GEMINI_BASE_URL": self.wire.url,
            "GOOGLE_VERTEX_BASE_URL": self.wire.url,
            "ANTHROPIC_API_URL": self.wire.url,
        }
        patch = mock.patch.dict(os.environ, endpoints)
        patch.start()
        self.addCleanup(patch.stop)
        config = _config(self.wire.url)
        secrets = {"secret:k": Secret("fake")}
        self.target_of = lambda ref: target_for(config, ref, secrets=secrets, unavailable={})

    def _turn(self, agent: Any, thread_id: str) -> list[Any]:
        async def run() -> list[Any]:
            return [event async for event in astream_agent_iter(agent, "go", thread_id=thread_id)]

        return asyncio.run(run())


class EveryRoute(Wired):
    def _one_turn(self, route: str) -> list[Any]:
        model = chat_model(self.target_of(ROUTES[route]), thinking=ThinkingLevel.MEDIUM)
        agent = create_agent(model, [ping], checkpointer=InMemorySaver())
        return self._turn(agent, f"t-{route}")

    def test_gives_the_same_turn(self) -> None:
        for route in ROUTES:
            with self.subTest(route=route):
                self.assertEqual(shape(self._one_turn(route)), TURN)

    def test_shows_what_was_thought_and_keeps_it_out_of_the_answer(self) -> None:
        for route in ROUTES:
            with self.subTest(route=route):
                events = self._one_turn(route)
                done = [e.data for e in events if e.kind == "thinking_done"]
                self.assertEqual(len(done), 2)
                self.assertTrue(all("THOUGHT" in d["text"] for d in done))
                final = next(e.data for e in events if e.kind == "final")
                self.assertIn("ANSWER", json.dumps(final))
                self.assertNotIn("THOUGHT", json.dumps(final))

    def test_keeps_every_word_of_a_reply_that_came_in_pieces(self) -> None:
        for route in ("vertex", "google", "vertex, Gemini 4", "google, Gemini 4"):
            with self.subTest(route=route):
                final = next(e.data for e in self._one_turn(route) if e.kind == "final")
                self.assertIn("ANSWER at index 3.", json.dumps(final))

    def test_reports_the_real_token_count_where_the_provider_gives_one(self) -> None:
        for route in ("vertex", "google", "openrouter"):
            with self.subTest(route=route):
                done = next(e.data for e in self._one_turn(route) if e.kind == "thinking_done")
                self.assertEqual((done["tokens"], done["exact"]), (USAGE["thinking"], True))

    def test_gemini_keeps_its_signature_and_drops_its_thought(self) -> None:
        for route in ("vertex", "google", "vertex, Gemini 4", "google, Gemini 4"):
            with self.subTest(route=route):
                self.wire.seen.clear()
                self._one_turn(route)
                second = self.wire.seen[1][1]
                model_parts = [
                    part
                    for content in second["contents"]
                    if content["role"] == "model"
                    for part in content["parts"]
                ]
                self.assertTrue(any("thoughtSignature" in part for part in model_parts))
                self.assertNotIn("GEMINI THOUGHT", json.dumps(second))

    def test_claude_gets_its_thinking_back_exactly(self) -> None:
        self._one_turn("anthropic")
        blocks = self.wire.bodies("/v1/messages")[1]["messages"][1]["content"]
        thinking = next(block for block in blocks if block["type"] == "thinking")
        self.assertEqual(
            (thinking["thinking"], thinking["signature"]), ("CLAUDE THOUGHT", "CLAUDE-SIG")
        )

    def test_a_routed_claude_gets_its_reasoning_back_whole(self) -> None:
        self._one_turn("openrouter")
        turn = self.wire.bodies("/openrouter/")[1]["messages"][1]
        detail = turn["reasoning_details"][0]
        self.assertEqual((detail["text"], detail["signature"]), ("ROUTER THOUGHT", "ROUTER-SIG"))
        self.assertEqual(detail["format"], "anthropic-claude-v1")

    def test_ollama_is_sent_no_field_it_did_not_ask_for(self) -> None:
        self._one_turn("ollama")
        turn = self.wire.bodies("/ollama/")[1]["messages"][1]
        self.assertFalse({"reasoning", "reasoning_details", "reasoning_content"} & set(turn))


class AChatThatMoves(Wired):
    """Vertex, OpenRouter, Claude and back, in one thread."""

    PATH = ("vertex", "openrouter", "anthropic", "vertex")

    def _move(self) -> list[list[Any]]:
        models = Models(self.target_of)
        models.reference = ROUTES["vertex"]
        built = self.target_of(ROUTES["vertex"])
        switch = ModelSwitchMiddleware(Chooser(models), task="chat", built=built, temperature=0.1)
        agent = create_agent(
            models.pooled(built, temperature=0.1).model,
            [ping],
            middleware=[switch],
            checkpointer=InMemorySaver(),
        )
        turns = []
        for route in self.PATH:
            models.reference = ROUTES[route]
            turns.append(self._turn(agent, "moved"))
        return turns

    def test_gives_the_same_turn_on_each_stop(self) -> None:
        for turn in self._move():
            self.assertEqual(shape(turn), TURN)

    def test_never_shows_a_provider_what_another_wrote(self) -> None:
        self._move()
        foreign = {
            "/openrouter/": ("CLAUDE THOUGHT", "CLAUDE-SIG", "GEMINI THOUGHT", "thoughtSignature"),
            "/v1/messages": ("ROUTER-SIG", "ROUTER THOUGHT", "GEMINI THOUGHT", "reasoning_details"),
            "generateContent": ("CLAUDE-SIG", "ROUTER-SIG", "CLAUDE THOUGHT", "ROUTER THOUGHT"),
        }
        self.assertEqual(len(self.wire.seen), 8)
        for path, body in self.wire.seen:
            sent = json.dumps(body)
            for part, marks in foreign.items():
                if part.lower() in path.lower():
                    for mark in marks:
                        self.assertNotIn(mark, sent, f"{mark} reached {path}")

    def test_lets_each_stop_carry_on_through_its_own_tool_call(self) -> None:
        """The second call of each turn is the one that fails without its signature."""
        self._move()
        seconds = [json.dumps(body) for _, body in self.wire.seen[1::2]]
        needs = ("thoughtSignature", "ROUTER-SIG", "CLAUDE-SIG", "thoughtSignature")
        self.assertEqual(len(seconds), len(needs))
        for sent, signature in zip(seconds, needs, strict=True):
            self.assertIn(signature, sent)

    def test_keeps_the_words_of_every_stop(self) -> None:
        self._move()
        last = json.dumps(self.wire.seen[-1][1])
        for answer in ("GEMINI ANSWER", "ROUTER ANSWER", "CLAUDE ANSWER"):
            self.assertIn(answer, last)


if __name__ == "__main__":
    unittest.main()
