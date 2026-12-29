"""A conversation's turn runs on the model chosen when it started, and never changes mid-turn.

Real agent graphs (``create_agent``) with scripted models; nothing is sent. The
"models" are fakes keyed by target, so each answer names the model that wrote it.
"""

from __future__ import annotations

import asyncio
import logging
import unittest
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables.config import var_child_runnable_config
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt
from pydantic import Field

from yuyutsava.core.model_choice import BackgroundChooser, ModelChooser
from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.failures import ModelGaveUp
from yuyutsava.llm.handle import ModelHandle
from yuyutsava.llm.quirks.history_portable import STAMP, THINKING_REFUSED, writer_of
from yuyutsava.llm.switch import (
    MODEL_HEADER,
    THINKING_HEADER,
    BackgroundSwitchMiddleware,
    ModelSwitchMiddleware,
    TurnThinkingHeader,
)
from yuyutsava.llm.target import target_for
from yuyutsava.llm.thinking import (
    NO_THINKING,
    ThinkingLevel,
    facts,
    gemini_style,
    known_thinking,
)
from yuyutsava.storage.models import ALL_SUBAGENTS, ModelChoice, Session
from yuyutsava.storage.sessions.store import SessionNotFound

CONFIG = load_text(
    "version = 1\n"
    '[defaults]\nmodel = "local/a"\n'
    '[providers.local]\ntype = "ollama"\n'
    '[providers.other]\ntype = "ollama"\n'
)


def _target(reference: str):
    return target_for(CONFIG, reference, secrets={}, unavailable={})


class _Scripted(FakeMessagesListChatModel):
    """Says its own name (or calls a tool first, when told to), and records what it was sent."""

    seen: list[list[BaseMessage]] = Field(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        return super()._generate(messages, stop, run_manager, **kwargs)


def _says(name: str, *, calls: str | None = None) -> _Scripted:
    first = (
        AIMessage(
            content=[{"type": "thinking", "thinking": "t", "signature": f"{name}-SIG"}],
            tool_calls=[{"name": calls, "args": {}, "id": f"call-{name}", "type": "tool_call"}],
        )
        if calls
        else AIMessage(content=name)
    )
    responses = [first, AIMessage(content=name)] if calls else [first]
    return _Scripted(responses=responses)


class _Models:
    """A TaskModelSource double: each task's reference, and one scripted model per target."""

    def __init__(self, **models: _Scripted) -> None:
        self.tasks: dict[str, str] = {"chat": "local/a", "subagent": "local/a"}
        self.models = models
        self.levels: list = []
        self.styles: dict = {}
        self.generation = 1
        self.built: list[str] = []

    def target(self, task: str):
        key = "subagent" if task.startswith("subagent.") else task
        return _target(self.tasks[key])

    def resolve(self, reference: str):
        return _target(reference)

    def pooled(self, target, *, temperature: float, thinking=None, plain: bool = False):
        self.built.append(target.reference)
        self.levels.append(thinking)
        name = "plain" if plain else target.model
        style = NO_THINKING if plain else self.styles.get(target.model, NO_THINKING)
        return ModelHandle(
            model=self.models[name], name=target.model, provider=target.type, thinking=style
        )

    def edit(self, task: str, reference: str) -> None:
        """What a models.toml edit does: a new generation with a new task model."""
        self.tasks[task] = reference
        self.generation += 1


class _Sessions:
    """A session store that knows one conversation's model choice."""

    def __init__(self, choices: dict[str, ModelChoice]) -> None:
        self.choices = choices

    async def get(self, session_id: str) -> Session:
        if session_id not in self.choices:
            raise SessionNotFound(session_id)
        return Session(
            id=session_id,
            thread_id=session_id,
            workspace=Path("/w"),
            status="idle",
            created_at=0.0,
            updated_at=0.0,
            message_count=0,
            memory_files_count=0,
            db_row_bytes=0,
            task_preview="",
            models=self.choices[session_id],
        )


def _agent(
    built_model, models: _Models, *, task="chat", sessions=None, tools=(), saver=None, retarget=None
):
    models.models.setdefault("a", built_model)
    switch = ModelSwitchMiddleware(
        ModelChooser(models, sessions),
        task=task,
        built=_target("local/a"),
        temperature=0.1,
        retarget_prompt=retarget,
    )
    agent = create_agent(
        built_model, tools=list(tools), middleware=[switch], checkpointer=saver or InMemorySaver()
    )
    return agent, switch


def _ask(agent, text: str, thread: str = "t1") -> list[BaseMessage]:
    config = {"configurable": {"thread_id": thread}}
    return asyncio.run(agent.ainvoke({"messages": [HumanMessage(text)]}, config))["messages"]


class NothingChanged(unittest.TestCase):
    def test_the_tasks_model_answers_through_the_one_path_there_is(self) -> None:
        models = _Models()
        agent, switch = _agent(_says("built"), models)
        self.assertEqual(_ask(agent, "hi")[-1].content, "built")
        self.assertEqual(models.built, ["local/a"])
        self.assertEqual(switch.active("t1").name, "a")

    def test_the_answer_names_the_model_that_wrote_it(self) -> None:
        agent, _ = _agent(_says("built"), _Models())
        self.assertEqual(writer_of(_ask(agent, "hi")[-1]), "local/a")


class AnEdit(unittest.TestCase):
    def test_applies_from_the_next_turn(self) -> None:
        models = _Models(b=_says("b"))
        agent, switch = _agent(_says("built"), models)
        self.assertEqual(_ask(agent, "one")[-1].content, "built")
        models.edit("chat", "local/b")
        messages = _ask(agent, "two")
        self.assertEqual(messages[-1].content, "b")
        self.assertEqual(writer_of(messages[-1]), "local/b")
        self.assertEqual(switch.active("t1").name, "b")

    def test_a_rotated_key_rebuilds_the_same_model(self) -> None:
        models = _Models(a=_says("rebuilt a"))
        agent, _ = _agent(_says("built"), models)
        models.generation += 1  # same target, new load (a new secret, say)
        self.assertEqual(_ask(agent, "hi")[-1].content, "rebuilt a")

    def test_never_applies_inside_a_tool_loop(self) -> None:
        models = _Models(b=_says("b"))

        @tool
        def look() -> str:
            """Look around."""
            models.edit("chat", "local/b")  # the edit lands mid-turn
            return "seen"

        agent, _ = _agent(_says("built", calls="look"), models, tools=[look])
        self.assertEqual(_ask(agent, "go")[-1].content, "built")
        self.assertEqual(_ask(agent, "again")[-1].content, "b")

    def test_a_switched_turn_keeps_its_model_through_a_reload(self) -> None:
        models = _Models(b=_says("b", calls="look"))

        @tool
        def look() -> str:
            """Look around."""
            models.generation += 1  # models.toml reloads mid-turn
            return "seen"

        agent, _ = _agent(_says("built"), models, tools=[look])
        models.edit("chat", "local/b")
        self.assertEqual(_ask(agent, "go")[-1].content, "b")
        self.assertEqual(models.built, ["local/b"])

    def test_a_paused_turn_resumes_on_its_own_model(self) -> None:
        models = _Models(b=_says("b"))

        @tool
        def approve() -> str:
            """Ask first."""
            return str(interrupt("ok?"))

        agent, _ = _agent(_says("built", calls="approve"), models, tools=[approve])
        config = {"configurable": {"thread_id": "t1"}}
        asyncio.run(agent.ainvoke({"messages": [HumanMessage("go")]}, config))
        models.edit("chat", "local/b")  # changed while the turn waits for approval
        result = asyncio.run(agent.ainvoke(Command(resume="yes"), config))
        self.assertEqual(result["messages"][-1].content, "built")


class ASwitchedConversation(unittest.TestCase):
    def test_sends_the_previous_models_turns_as_text_and_tool_calls(self) -> None:
        b = _says("b")
        models = _Models(b=b)
        agent, _ = _agent(_says("built", calls="look"), models, tools=[_look])
        _ask(agent, "go")
        models.edit("chat", "local/b")
        _ask(agent, "and now?")

        earlier = [m for m in b.seen[-1] if isinstance(m, AIMessage)]
        self.assertEqual(earlier[0].content, "")  # the thinking block stayed behind
        self.assertEqual([c["id"] for c in earlier[0].tool_calls], ["call-built"])
        self.assertNotIn(STAMP, earlier[0].response_metadata)


@tool
def _look() -> str:
    """Look around."""
    return "seen"


class ThePrompt(unittest.TestCase):
    def test_is_rewritten_for_the_model_a_switched_turn_runs_on(self) -> None:
        calls: list = []

        def retarget(system_message, built, model):
            calls.append((built.responses[0].content, model.responses[0].content))
            return system_message

        models = _Models(b=_says("b"))
        agent, _ = _agent(_says("built"), models, retarget=retarget)
        _ask(agent, "one")
        models.edit("chat", "local/b")
        _ask(agent, "two")
        self.assertEqual(calls[-1], ("built", "b"))


class ASessionsChoice(unittest.TestCase):
    def test_wins_over_the_task(self) -> None:
        models = _Models(b=_says("b"))
        sessions = _Sessions({"t1": ModelChoice(model="other/b")})
        agent, _ = _agent(_says("built"), models, sessions=sessions)
        messages = _ask(agent, "hi")
        self.assertEqual(messages[-1].content, "b")
        self.assertEqual(writer_of(messages[-1]), "other/b")

    def test_a_thread_without_a_session_follows_the_task(self) -> None:
        agent, _ = _agent(_says("built"), _Models(), sessions=_Sessions({}))
        self.assertEqual(_ask(agent, "hi", thread="no-session")[-1].content, "built")

    def test_a_model_models_toml_no_longer_has_falls_back_and_says_so(self) -> None:
        sessions = _Sessions({"t1": ModelChoice(model="gone")})
        agent, _ = _agent(_says("built"), _Models(), sessions=sessions)
        with self.assertLogs("yuyutsava.core.model_choice", logging.WARNING) as logs:
            self.assertEqual(_ask(agent, "hi")[-1].content, "built")
        self.assertIn("'gone'", logs.output[0])

    def test_a_subagent_reads_its_own_entry(self) -> None:
        models = _Models(b=_says("b"))
        sessions = _Sessions(
            {"t1": ModelChoice(model="local/a", subagents=((ALL_SUBAGENTS, "other/b"),))}
        )
        agent, _ = _agent(_says("built"), models, task="subagent.researcher", sessions=sessions)
        self.assertEqual(_ask(agent, "hi")[-1].content, "b")


class TheLevel(unittest.TestCase):
    def test_a_chats_choice_reaches_the_build(self) -> None:
        models = _Models()
        sessions = _Sessions({"t1": ModelChoice(thinking="high")})
        agent, _ = _agent(_says("built"), models, sessions=sessions)
        _ask(agent, "hi")
        self.assertEqual(models.levels, [ThinkingLevel.HIGH])

    def test_nothing_chosen_is_the_models_own_level(self) -> None:
        models = _Models()
        agent, _ = _agent(_says("built"), models, sessions=_Sessions({"t1": ModelChoice()}))
        _ask(agent, "hi")
        self.assertEqual(models.levels, [_target("local/a").thinking])

    def test_a_helper_follows_the_chat(self) -> None:
        models = _Models()
        sessions = _Sessions({"t1": ModelChoice(thinking="max")})
        agent, _ = _agent(_says("x"), models, task="subagent.researcher", sessions=sessions)
        _ask(agent, "hi")
        self.assertEqual(models.levels, [ThinkingLevel.MAX])

    def test_voice_stays_off_whatever_the_chat_chose(self) -> None:
        models = _Models()
        sessions = _Sessions({"t1": ModelChoice(thinking="max")})
        agent, _ = _agent(_says("built"), models, sessions=sessions)
        config = {"configurable": {"thread_id": "t1", "modality": "voice"}}
        asyncio.run(agent.ainvoke({"messages": [HumanMessage("hi")]}, config))
        self.assertEqual(models.levels, [ThinkingLevel.OFF])

    def test_a_change_never_lands_inside_a_tool_loop(self) -> None:
        """Claude silently stops thinking if its settings change between tool calls."""
        models = _Models()
        sessions = _Sessions({"t1": ModelChoice(thinking="low")})

        @tool
        def look() -> str:
            """Look around."""
            sessions.choices["t1"] = ModelChoice(thinking="max")
            return "seen"

        agent, _ = _agent(_says("built", calls="look"), models, sessions=sessions, tools=[look])
        _ask(agent, "go")
        self.assertEqual(models.levels, [ThinkingLevel.LOW])

    def test_a_task_started_in_a_turn_is_told_that_turns_level(self) -> None:
        models = _Models()
        sessions = _Sessions({"t-header": ModelChoice(thinking="high")})
        heard: list[dict] = []

        @tool
        def start() -> str:
            """Start a task."""
            heard.append(dict(TurnThinkingHeader()))
            return "started"

        agent, _ = _agent(_says("built", calls="start"), models, sessions=sessions, tools=[start])
        _ask(agent, "go", thread="t-header")
        self.assertEqual(heard, [{THINKING_HEADER: "high"}])

    def test_outside_a_turn_the_header_says_nothing(self) -> None:
        self.assertEqual(dict(TurnThinkingHeader()), {})


class _Refused(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class _Refuses(_Scripted):
    """A model that turns its request down, as a provider does."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise _Refused(self.message, getattr(self, "status_code", 400))


def _refusing(message: str) -> tuple[_Models, Any]:
    refuses = _Refuses(responses=[AIMessage("never")])
    object.__setattr__(refuses, "message", message)
    models = _Models(a=refuses, plain=_says("answered plainly"))
    models.styles["a"] = gemini_style("gemini-3.5-flash")
    agent, switch = _agent(_says("unused"), models)
    return models, agent


class ARefusal(unittest.TestCase):
    def tearDown(self) -> None:
        facts._known.clear()

    def test_of_thinking_costs_a_notice_not_a_chat(self) -> None:
        _, agent = _refusing("thinking_level is not supported by this model")
        last = _ask(agent, "hi")[-1]
        self.assertEqual(last.content, "answered plainly")
        self.assertTrue(last.response_metadata[THINKING_REFUSED])

    def test_is_remembered_once_the_retry_works(self) -> None:
        _, agent = _refusing("reasoning effort not allowed")
        _ask(agent, "hi")
        self.assertTrue(known_thinking("local", "a").refused)

    def test_about_something_else_is_not_ours_to_catch(self) -> None:
        _, agent = _refusing("the image is too large")
        with self.assertRaises(_Refused):
            _ask(agent, "hi")
        self.assertIsNone(known_thinking("local", "a"))

    def test_a_retry_that_fails_too_remembers_nothing(self) -> None:
        models, agent = _refusing("thinking is not supported")
        refuses = _Refuses(responses=[AIMessage("never")])
        object.__setattr__(refuses, "message", "thinking and everything else")
        models.models["plain"] = refuses
        with self.assertRaises(_Refused):
            _ask(agent, "hi")
        self.assertIsNone(known_thinking("local", "a"))

    def test_a_model_sent_nothing_about_thinking_has_nothing_to_retry(self) -> None:
        _, agent = _refusing("thinking is not supported")
        agent_models = _Models(a=_Refuses(responses=[AIMessage("never")]))
        object.__setattr__(agent_models.models["a"], "message", "thinking")
        agent, _ = _agent(_says("x"), agent_models)
        with self.assertRaises(_Refused):
            _ask(agent, "hi")


class ABackgroundTask(unittest.TestCase):
    """It may run in another process, so its level comes with it, on the run."""

    def _thinking(self, configurable: dict) -> ThinkingLevel:
        chooser = BackgroundChooser(_Models(), _target("local/a"))
        token = var_child_runnable_config.set({"configurable": configurable})
        try:
            return asyncio.run(chooser.thinking("t", "subagent.x", _target("local/a")))
        finally:
            var_child_runnable_config.reset(token)

    def test_thinks_as_the_chat_that_started_it(self) -> None:
        self.assertEqual(self._thinking({THINKING_HEADER: "max"}), ThinkingLevel.MAX)

    def test_started_with_no_level_thinks_as_the_model_does(self) -> None:
        self.assertEqual(self._thinking({}), _target("local/a").thinking)

    def test_keeps_the_hosts_model(self) -> None:
        target = _target("local/a")
        chooser = BackgroundChooser(_Models(), target)
        self.assertIs(asyncio.run(chooser.choose("t", "subagent.x")), target)


class Stamping(unittest.TestCase):
    def test_reaches_an_extended_response(self) -> None:
        from langchain.agents.middleware.types import ExtendedModelResponse, ModelResponse

        from yuyutsava.llm import switch as model_switch

        response = ExtendedModelResponse(model_response=ModelResponse(result=[AIMessage("x")]))
        stamped: Any = model_switch._stamp(response, "local/a")
        self.assertEqual(writer_of(stamped.model_response.result[0]), "local/a")


if __name__ == "__main__":
    unittest.main()


class ABackgroundTask(unittest.TestCase):
    """Nobody watches it, so its failure is one line and it is continued by request."""

    def setUp(self) -> None:
        self.steps: list[str] = []
        refuses = _Refuses(responses=[AIMessage("never")])
        object.__setattr__(refuses, "message", "Your project is not allowed to use this model.")
        object.__setattr__(refuses, "status_code", 403)
        self.models = _Models(a=refuses, b=_says("answered by b"))
        self.agent = create_agent(
            self.models.models["a"],
            tools=[],
            middleware=[
                BackgroundSwitchMiddleware(
                    BackgroundChooser(self.models, _target("local/a")),
                    task="subagent.researcher",
                    built=_target("local/a"),
                    temperature=0.1,
                )
            ],
            checkpointer=InMemorySaver(),
        )

    def run_it(self, given: Any, **settings: str) -> list[BaseMessage]:
        config = {"configurable": {"thread_id": "task-1", **settings}}
        return asyncio.run(self.agent.ainvoke(given, config))["messages"]

    def test_stops_with_a_reason_a_person_can_read(self) -> None:
        with self.assertRaises(ModelGaveUp) as stopped:
            self.run_it({"messages": [HumanMessage("hi")]})
        self.assertEqual(
            str(stopped.exception), "Your account can't use A. Waiting won't fix this."
        )

    def test_carries_on_where_it_stopped_on_the_model_asked_for(self) -> None:
        with self.assertRaises(ModelGaveUp):
            self.run_it({"messages": [HumanMessage("hi")]})
        messages = self.run_it(None, **{MODEL_HEADER: "local/b"})
        self.assertEqual([m.content for m in messages], ["hi", "answered by b"])

    def test_asked_for_nothing_else_tries_its_own_again(self) -> None:
        for given in ({"messages": [HumanMessage("hi")]}, None):
            with self.assertRaises(ModelGaveUp):
                self.run_it(given)
        self.assertNotIn("local/b", self.models.built)
