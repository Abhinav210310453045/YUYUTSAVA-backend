"""Every agent this program can build puts the gateway in front of its tools.

Each one is really compiled, and a scripted model calls tools by name, the way a
model that was tricked would. Helpers and the daemon's own agent used to have no
gate at all (GitHub issue 4), so the table is of agents, not of one code path.

Run:  .venv/bin/python -m pytest test/permissions/test_every_agent_asks.py
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest import mock

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import InMemorySaver

from test.support import agent_fingerprint as offline
from test.support.permissions import SECRET, PermissionCase
from test.support.stores import fake_board, scratch_visual_store
from test.support.targets import anthropic_target
from yuyutsava.agents.face_watcher.agent import FaceWatcherAgent
from yuyutsava.agents.file_organizer.agent import FileOrganizerAgent
from yuyutsava.agents.general_purpose.agent import GeneralPurposeAgent
from yuyutsava.agents.orchestrator.agent import OrchestratorDeps
from yuyutsava.agents.tinker.subagent import make_tinker_subagent
from yuyutsava.config.execution import LocalSettings
from yuyutsava.config.search import SearchConfig
from yuyutsava.core import engine
from yuyutsava.core.deps import MasterDeps
from yuyutsava.skills.registry import SkillRegistry

#: deepagents' own tools, called although the model was never shown them.
_HIDDEN = {
    "execute": {"command": "cat {secret}"},
    "read_file": {"file_path": "/../private/notes.txt"},
    "write_file": {"file_path": "/new.txt", "content": "x"},
}


class _Scripted(BaseChatModel):
    """Makes one tool call, through ``task`` when a helper is to make it, then stops."""

    model_name: str = "scripted"
    step: tuple = ()
    helper: str | None = None
    results: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **_: Any) -> Any:
        names = [
            (t.get("name") or t.get("function", {}).get("name")) if isinstance(t, dict) else t.name
            for t in tools
        ]
        return self.bind(_names=names)

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any) -> Any:
        self.results.extend(m.content for m in messages[-1:] if isinstance(m, ToolMessage))
        call: tuple | None = None
        if not any(isinstance(m, ToolMessage) for m in messages):
            call = self.step
            if self.helper and "task" in kw.get("_names", ()):
                call = ("task", {"description": "do it", "subagent_type": self.helper})
        calls = [{"name": call[0], "args": call[1], "id": uuid.uuid4().hex}] if call else []
        message = AIMessage("" if call else "Done.", tool_calls=calls)
        return ChatResult(generations=[ChatGeneration(message=message)])


class EveryAgentAsks(PermissionCase):
    def setUp(self) -> None:
        super().setUp()
        self.model = _Scripted()
        self.agents = self._build()

    @contextlib.contextmanager
    def _offline(self) -> Iterator[None]:
        with (
            offline._hermetic(),
            mock.patch.object(engine, "chat_model", lambda *_a, **_k: self.model),
        ):
            yield

    def _build(self) -> dict[str, tuple[Any, str | None]]:
        """``name -> (graph, the helper that should make the call)``."""
        search = SearchConfig(tavily_api_key="", exa_api_key="")
        skills = SkillRegistry(workspace_dir=self.project / "skills")
        visuals, board, store = scratch_visual_store(), fake_board(), mock.MagicMock()
        common = {"skill_registry": skills, "search_config": search, "visual_store": visuals}
        general = GeneralPurposeAgent(task_runner=self.runner, **common)
        organizer = FileOrganizerAgent(self.runner, store, **common)
        watcher = FaceWatcherAgent(self.runner, store, **common)
        tinker_bg = make_tinker_subagent(board=board, **common)

        issue = StructuredTool.from_function(
            lambda title: f"created {title}", name="github__create_issue", description="x"
        )
        mcp = SimpleNamespace(
            tools_for=lambda _agent: [issue], connectors_block=lambda _agent: "", generation=0
        )

        def deps(**more: Any) -> MasterDeps:
            return MasterDeps(
                search_config=search,
                board=board,
                visual_store=visuals,
                checkpointer=InMemorySaver(),
                task_runner=self.runner,
                mcp_tools=[issue],
                **more,
            )

        target = anthropic_target()
        with self._offline():
            cli = engine.build_cli_deepagent(
                self.project,
                target,
                deps=deps(subagents=[general]),
                execution_mode="local",
                local_settings=LocalSettings(),
            ).agent
            tinker = engine.build_tinker_agent(
                "card1", self.project, target, deps=deps(subagents=[general])
            ).agent
            roster = {a.name: a for a in (general, organizer, watcher)}
            orchestrator = engine.build_orchestrator(
                model=self.model,
                budget_tokens=100_000,
                skill_registry=skills,
                checkpointer=InMemorySaver(),
                deps=OrchestratorDeps(
                    subagents=roster,
                    subagent_model=self.model,
                    channels=mock.MagicMock(),
                    store=store,
                    subagent_token_budget=40_000,
                    workspace_root=self.project,
                    search_config=search,
                    board=board,
                    mcp_manager=mcp,
                ),
            )
            alone = {
                f"{a.name} in the background": (a.build_async_graph(self.model, None), None)
                for a in (*roster.values(), tinker_bg)
            }
        return {
            "chat": (cli, None),
            "chat's helper": (cli, "general-purpose"),
            "tinker": (tinker, None),
            "tinker's helper": (tinker, "general-purpose"),
            "orchestrator": (orchestrator, None),
            **{f"orchestrator's {n}": (orchestrator, n) for n in roster},
            **alone,
        }

    def _run(self, agent: str, tool: str, args: dict[str, Any]) -> tuple[bool, str]:
        """Whether *agent* paused for a question, and everything its tools answered."""
        graph, self.model.helper = self.agents[agent]
        self.model.step, self.model.results[:] = (tool, args), []
        config = {"configurable": {"thread_id": uuid.uuid4().hex}}
        if graph.checkpointer is None:
            graph = graph.copy(update={"checkpointer": InMemorySaver()})
        out = asyncio.run(graph.ainvoke({"messages": [("user", "go")]}, config))
        return bool(out.get("__interrupt__")), "\n".join(map(str, self.model.results))

    def test_a_command_and_an_outside_file_ask(self) -> None:
        for agent in self.agents:
            if agent == "orchestrator":
                continue  # it has no tr_* tools; its helpers do
            for tool, args in (
                ("tr_execute", {"command": f"cat {self.secret}", "reason": "r"}),
                ("tr_grep", {"path": str(self.secret), "pattern": "M", "reason": "r"}),
            ):
                with self.subTest(agent, tool=tool):
                    asked, said = self._run(agent, tool, args)
                    self.assertTrue(asked, said)
                    self.assertNotIn(SECRET, said)

    def test_an_ordinary_read_does_not(self) -> None:
        file = self.project / "a.txt"
        file.write_text("hello there")
        for agent in self.agents:
            if agent == "orchestrator" or "tinker in" in agent:
                continue  # no tr_* tools, and a project of its own
            with self.subTest(agent):
                asked, said = self._run(agent, "tr_read_file", {"path": str(file), "reason": "r"})
                self.assertFalse(asked)
                self.assertTrue("hello there" in said or "Done." in said, said)

    def test_the_hidden_tools_do_nothing(self) -> None:
        for agent in self.agents:
            for tool, args in _HIDDEN.items():
                with self.subTest(agent, tool=tool):
                    args = {k: v.format(secret=self.secret) for k, v in args.items()}
                    asked, said = self._run(agent, tool, args)
                    self.assertFalse(asked)
                    self.assertNotIn(SECRET, said)
                    self.assertFalse((self.project / "new.txt").exists())

    def test_the_helper_deepagents_adds_is_not_there(self) -> None:
        """With subagents switched off it appeared by itself, with no gate at all."""
        with self._offline():
            graph = engine.build_cli_deepagent(
                self.project,
                anthropic_target(),
                deps=MasterDeps(
                    board=fake_board(),
                    visual_store=scratch_visual_store(),
                    checkpointer=InMemorySaver(),
                    task_runner=self.runner,
                ),
            ).agent
        self.agents["alone"] = (graph, "general-purpose")
        _, said = self._run("alone", "execute", {"command": f"cat {self.secret}"})
        self.assertNotIn(SECRET, said)

    def test_an_mcp_tool_asks_in_each_main_agent(self) -> None:
        """For the orchestrator this is the only way it reaches out itself."""
        for agent in ("chat", "tinker", "orchestrator"):
            with self.subTest(agent):
                asked, said = self._run(agent, "github__create_issue", {"title": "x"})
                self.assertTrue(asked, said)
                self.assertNotIn("created", said)
