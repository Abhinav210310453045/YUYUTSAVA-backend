"""
BaseSubAgent — abstract base class for all future LLM sub-agents in YUYUTSAVA.

Every sub-agent that needs filesystem access must subclass this and:
  1. Set ``name``, ``description``, ``system_prompt`` as class attributes or properties.
  2. Optionally override ``extra_tools()`` to add domain-specific tools.
  3. Call ``build_react_agent(model, checkpointer)`` to get a runnable LangGraph graph.

The base class wires in the four TaskRunner tools automatically, so sub-agents
have a consistent, permission-gated filesystem interface without any boilerplate.

Example::

    class ResearchAgent(BaseSubAgent):
        name = "research-agent"
        description = "Reads external data files and writes analysis to workspace."
        system_prompt = "You are a research agent. Use tr_read_file for external data..."

        def extra_tools(self) -> list[BaseTool]:
            from my_tools import web_search
            return [web_search]

    agent_graph = ResearchAgent(task_runner).build_react_agent(model, checkpointer)
    result = await agent_graph.ainvoke({"messages": [HumanMessage("analyse /home/user/data.csv")]})
"""

from __future__ import annotations

import fnmatch
from abc import ABC, abstractmethod
from typing import Any, Sequence

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from yuyutsava.agents.prompts import permission_rules, workspace_state_block
from yuyutsava.agents.task_runner.agent import TaskRunnerAgent
from yuyutsava.agents.task_runner.tools import bind_tools
from yuyutsava.config.search import SearchConfig
from yuyutsava.discovery.tool_registry import ToolRegistry
from yuyutsava.llm.switch import TurnThinkingHeader
from yuyutsava.mcp.loader import MCPClientManager
from yuyutsava.memory.tools import make_memory_tools
from yuyutsava.permissions import Gateway
from yuyutsava.platform import host_profile
from yuyutsava.policy.adapter import LangChainPolicyAdapter, collapse_policy_adapters
from yuyutsava.policy.builtin.permission import GatewayPolicy
from yuyutsava.ports import CapEnforcer, MemoryStore
from yuyutsava.skills.registry import SkillRegistry
from yuyutsava.skills.tools import make_read_skill_tool, make_skill_tools
from yuyutsava.storage.paths import WorkspaceLayout
from yuyutsava.visuals.tools import make_visual_tools
from yuyutsava.websearch.tools import make_search_tools

# What a person sees of a subagent is what it writes. Left to itself one goes
# straight from tool to tool and says nothing until its summary, so a task that
# ran for minutes looked like a list of function calls.
_KEEP_THE_USER_POSTED = """## KEEP THE USER POSTED

The user watches your work as it happens and sees what you write between steps.
Before each step or group of steps, write one short plain sentence saying what
you are about to do, and say what you found when it matters. Your summary still
comes last."""


class BaseSubAgent(ABC):
    """
    Abstract base for all YUYUTSAVA LLM sub-agents.

    Provides automatic TaskRunner tool wiring and a consistent
    ``build_react_agent()`` / ``as_deepagents_subagent_spec()`` interface.
    """

    # Class attribute. Subclasses set ``False`` to opt out of background mode.
    supports_async: bool = True

    def __init__(
        self,
        task_runner: TaskRunnerAgent,
        skill_registry: SkillRegistry | None = None,
        # Subagents learn by default — sk_write_skill with agent scoping keeps
        # task-specific skills out of other agents' way (scope="own" tags them
        # with self.name; masters still see everything). Purely reactive agents
        # (triage, face_watcher) pass False explicitly where constructed.
        can_write_skills: bool = True,
        search_config: SearchConfig | None = None,
        mcp_manager: MCPClientManager | None = None,
        # Typed against yuyutsava.ports, a leaf, so the types are real despite
        # agents and the store packages importing each other.
        cap_enforcer: CapEnforcer | None = None,
        memory_store: MemoryStore | None = None,
        skill_store: object | None = None,  # skills.store.SkillStore; for dual-write indexing
        visual_store: object | None = None,  # visuals.store.VisualStore; behind vis_*
    ) -> None:
        self._visual_store = visual_store
        self._task_runner = task_runner
        self._skill_registry = skill_registry
        self._can_write_skills = can_write_skills
        self._search_config = search_config
        self._mcp_manager = mcp_manager
        self._cap_enforcer = cap_enforcer
        self._memory_store = memory_store
        self._skill_store = skill_store

    # ------------------------------------------------------------------
    # Required overrides
    # ------------------------------------------------------------------

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique agent identifier, e.g. 'research-agent'."""

    @property
    @abstractmethod
    def description(self) -> str:
        """One-sentence description used by the parent agent when delegating."""

    @property
    @abstractmethod
    def system_prompt(self) -> str:
        """Full system instructions for this sub-agent's LLM."""

    # ------------------------------------------------------------------
    # Optional overrides
    # ------------------------------------------------------------------

    def extra_tools(self) -> list[BaseTool]:
        """
        Return agent-specific tools in addition to the TaskRunner tools.

        Override this in subclasses to add domain tools (web_search, etc.).
        """
        return []

    # ------------------------------------------------------------------
    # Provided by base class — do not override
    # ------------------------------------------------------------------

    @property
    def gateway(self) -> Gateway:
        """The permission gateway every tool of this agent goes through."""
        return self._task_runner.gateway

    def workspace_context_block(self) -> str:
        """Concrete WORKSPACE / SANDBOX / OUTPUT paths injected into the prompt.

        Subagents only see their static ``system_prompt``; the master's prompt
        (which carries the real paths) is invisible to them. Without this
        block, a subagent has no way to know where the sandbox actually lives
        and would hallucinate something like ``/sandbox`` when calling tr_*
        tools. Rendering the real paths from the task_runner ties the prompt
        to the live config rather than a guess.
        """
        ws = self._task_runner.workspace_root
        sb = self._task_runner.sandbox_root
        layout = WorkspaceLayout.for_workspace(ws, sandbox_override=sb)
        return (
            "## WORKSPACE CONTEXT\n"
            f"WORKSPACE_ROOT: {ws}\n"
            f"SANDBOX_ROOT:   {sb}\n"
            f"OUTPUT_DIR:     {layout.outputs}\n"
            f"STATE_DIR:      {layout.state}\n"
            "All tr_* tools take REAL absolute paths. Pass paths under "
            "WORKSPACE_ROOT for workspace ops; under SANDBOX_ROOT for scratch "
            "work (tr_execute_in_sandbox cwd is SANDBOX_ROOT). Deliverables go "
            "under OUTPUT_DIR. Do NOT invent paths like /sandbox, /workspace, "
            "or /tmp — they will not exist.\n\n"
            f"{permission_rules(layout)}\n{self._task_runner.exec_backend.note()}\n\n"
            f"{workspace_state_block(layout)}\n"
        )

    def rendered_system_prompt(self) -> str:
        """``system_prompt`` with the workspace-context block + host passport appended."""

        base = self.system_prompt.rstrip()
        return (
            f"{base}\n\n{_KEEP_THE_USER_POSTED}\n\n"
            f"{self.workspace_context_block()}\n\n{host_profile().prompt_block()}"
        )

    def task_runner_tools(self) -> list[BaseTool]:
        """Return the tr_* tools bound to this agent's TaskRunnerAgent.

        Every family ``bind_tools`` builds, not a fixed subset.

        ``self.name`` is threaded into each tool so HITL interrupts carry the
        subagent's identity in their ``agent_path`` (e.g. ``orchestrator/file-organizer``).
        """
        return bind_tools(self._task_runner, agent_name=self.name)

    def skill_tools(self) -> list[BaseTool]:
        """Return skill tools based on the can_write_skills flag.

        With ``can_write_skills`` (the default, True) returns both sk_read_skill
        and sk_write_skill; with it off, read-only access.
        """
        if self._skill_registry is None:
            return []
        if self._can_write_skills:
            # Pass the store so sk_write_skill dual-writes (disk + semantic
            # index), making a skill learned this run recallable immediately.
            # agent_name lets scope="own" writes tag the skill with this
            # subagent's identity.
            return make_skill_tools(self._skill_registry, self._skill_store, agent_name=self.name)
        return [make_read_skill_tool(self._skill_registry)]

    def memory_tools(self) -> list[BaseTool]:
        """Return mem_search / mem_save when a memory store is wired.

        Lets a subagent persist a durable user preference/rule it learns
        (``mem_save(..., kind="preference")``) so YUYUTSAVA adapts across runs.
        """
        if self._memory_store is None:
            return []

        return make_memory_tools(self._memory_store)

    #: Whether this subagent gets every configured ws_* tool, or only the ones
    #: its visible skills ask for. Skill-driven is the default: ``pdf-to-archive``
    #: declares no ws_* tool, so ``file-organizer`` gets none, and a future skill
    #: that declares one picks it up without code. An agent whose job is
    #: researching arbitrary things cannot be anticipated by a skill list, so the
    #: generalist fallback and the tinker agent set this instead of each writing
    #: the same override.
    wants_all_search_tools: bool = False

    def search_tools(self) -> list[BaseTool]:
        """The ws_* tools this subagent may use.

        Deduped by name when both rules apply. ``ToolRegistry`` keys by name
        anyway, but deduping here keeps ``all_tools()`` clean.
        """
        if self._search_config is None:
            return []
        declared = self._skill_declared_search_tools()
        if not self.wants_all_search_tools:
            return declared
        by_name = {
            t.name: t
            for t in make_search_tools(self._search_config, cap_enforcer=self._cap_enforcer)
        }
        for tool in declared:
            by_name.setdefault(tool.name, tool)
        return list(by_name.values())

    def _skill_declared_search_tools(self) -> list[BaseTool]:
        """The ws_* tools at least one visible skill names in ``requires_tools``."""
        if self._skill_registry is None:
            return []
        wanted: set[str] = set()
        for skill in self._skill_registry.scan(agent=self.name):
            for pat in skill.requires_tools:
                wanted.add(pat)
        if not wanted:
            return []

        all_tools = make_search_tools(self._search_config, cap_enforcer=self._cap_enforcer)
        return [t for t in all_tools if any(fnmatch.fnmatchcase(t.name, p) for p in wanted)]

    @property
    def mcp_generation(self) -> int | None:
        """Changes whenever one of this subagent's MCP servers comes up, fails or stops.

        ``None`` without an MCP manager. A graph host rebuilds a subagent's graph
        when it changes, so a server that came up late is reachable from its
        next run (:class:`yuyutsava.async_subagents.host.LatestGraph`).
        """
        return self._mcp_manager.generation if self._mcp_manager is not None else None

    def mcp_tools(self) -> list[BaseTool]:
        """Return MCP tools scoped to this subagent's ``name``.

        Empty list if no manager was provided or if the config's ``scopes``
        map has no entry for this agent (and ``default_scope`` is empty).
        """
        if self._mcp_manager is None:
            return []
        return self._mcp_manager.tools_for(self.name)

    def visual_tools(self) -> list[BaseTool]:
        """Return the vis_* tools so background subagents can produce visuals too.

        Files land in the workspace's ``.yuyutsava/outputs/visuals`` dir and are
        recorded in the visual store it was built with — the master's — so a
        chart made by a subagent shows up in the UI Artifacts panel exactly like
        one made by the master.
        """
        if self._visual_store is None:
            raise ValueError(f"{self.name}: no visual store was supplied for its vis_* tools")

        layout = WorkspaceLayout.for_workspace(
            self._task_runner.workspace_root,
            sandbox_override=self._task_runner.sandbox_root,
        )
        return make_visual_tools(self._visual_store, output_dir=layout.outputs)

    def all_tools(self) -> list[BaseTool]:
        """Combined list: TaskRunner + skill + memory + search + MCP + visual + extra_tools()."""
        return (
            self.task_runner_tools()
            + self.skill_tools()
            + self.memory_tools()
            + self.search_tools()
            + self.mcp_tools()
            + self.visual_tools()
            + self.extra_tools()
        )

    def build_tool_registry(self) -> ToolRegistry:
        """Build a ToolRegistry populated with all this agent's tools."""
        registry = ToolRegistry()
        registry.register_many(self.all_tools())
        return registry

    def build_react_agent(
        self,
        model: BaseChatModel,
        checkpointer: BaseCheckpointSaver | None,
    ) -> CompiledStateGraph:
        """
        Build a LangGraph react agent for this sub-agent.

        All tools are registered in the graph (so LangGraph can execute them).
        A ``tool_search`` tool is prepended so the agent can discover tool
        schemas on demand rather than having them all injected upfront.

        A checkpointer is **required** because the TaskRunner tools call
        ``interrupt()`` for HITL permission prompts, and LangGraph needs
        a checkpointer to persist state across interrupts.

        Args:
            model:        The LLM to use (ChatOpenAI or any BaseChatModel).
            checkpointer: A LangGraph checkpointer (e.g. MemorySaver()).

        Returns:
            A compiled LangGraph ``CompiledStateGraph`` ready for ``.ainvoke()``.
        """
        return self._graph(model, checkpointer=checkpointer)

    def _graph(
        self,
        model: BaseChatModel,
        *,
        middleware: Sequence[Any] = (),
        extra_tools: Sequence[BaseTool] = (),
        checkpointer: BaseCheckpointSaver | None = None,
    ) -> CompiledStateGraph:
        """This agent as a graph of its own, its gateway in front of every tool."""
        graph = create_agent(
            model=model,
            # tool_search is prepended so it appears first in the model's tool list.
            # All other tools follow — they're in the graph for execution, and their
            # schemas are served on demand via tool_search.
            tools=[
                self.build_tool_registry().make_tool_search_tool(),
                *self.all_tools(),
                *extra_tools,
            ],
            system_prompt=self.rendered_system_prompt(),
            middleware=collapse_policy_adapters(
                [
                    *middleware,
                    LangChainPolicyAdapter([GatewayPolicy(self.gateway, agent=self.name)]),
                ]
            ),
            checkpointer=checkpointer,
        )
        # Name the graph after the sub-agent so LangFuse traces show the real
        # agent name (e.g. "file-organizer") instead of a generic "LangGraph".
        graph.name = self.name
        return graph

    def as_deepagents_subagent_spec(self) -> dict[str, Any]:
        """
        Return a SubAgent spec dict compatible with ``create_deep_agent(subagents=...)``.

        This lets DeepAgent delegate to this sub-agent via its built-in ``task()`` tool
        without any additional wiring. The sub-agent receives TaskRunner tools + extra_tools.

        Usage::

            agent_spec = my_sub_agent.as_deepagents_subagent_spec()
            graph = create_deep_agent(model=model, backend=backend,
                                      subagents=[agent_spec], ...)
        """
        # Under the orchestrator these specs run with ToolFilterPolicy, which
        # hides the prefixed tools. Register them behind a tool_search gateway and
        # list their names in the prompt so the subagent can discover schemas on
        # demand instead of being blind to its own toolset.
        registry = self.build_tool_registry()
        prompt = self.rendered_system_prompt()
        catalog = registry.catalog_block()
        if catalog:
            prompt = f"{prompt}\n\n## AVAILABLE TOOLS (load a schema with tool_search before calling)\n{catalog}"
        return {
            "name": self.name,
            "description": self.description,
            "system_prompt": prompt,
            "tools": [registry.make_tool_search_tool(), *self.all_tools()],
        }

    # ------------------------------------------------------------------
    # Async (background) mode
    # ------------------------------------------------------------------

    def async_graph_id(self) -> str:
        """Stable graph_id used to register this subagent with the LangGraph host.

        Must be a Python-identifier-safe string after kebab→underscore conversion
        (see ``yuyutsava.async_subagents._lg_graphs``). Default: same as ``name``.
        """
        return self.name

    def async_subagent_name(self) -> str:
        """Name the master uses to invoke this subagent via ``start_async_task``.

        Suffix is load-bearing: ``AsyncSubAgentMiddleware`` rejects duplicate
        names, so the sync entry (``<name>``) and the async entry (``<name>-bg``)
        must differ.
        """
        return f"{self.name}-bg"

    def as_async_subagent_spec(self, url: str) -> dict[str, Any]:
        """Return an ``AsyncSubAgent`` TypedDict for ``create_deep_agent``.

        ``url`` is the base URL of an Agent Protocol server hosting this
        subagent's compiled graph (typically the in-process AsyncSubagentHost).
        Remote-hosted variants pass a different URL — same shape.
        """
        return {
            "name": self.async_subagent_name(),
            "description": f"[background] {self.description}",
            "graph_id": self.async_graph_id(),
            "url": url,
            # A task thinks as the chat that started it. Local only: a remote
            # peer's spec is built elsewhere, and keeps its own setting.
            "headers": TurnThinkingHeader(),
        }

    def build_async_graph(
        self,
        model: BaseChatModel,
        checkpointer: BaseCheckpointSaver,
        *,
        middleware: Sequence[Any] | None = None,
        extra_tools: Sequence[BaseTool] | None = None,
    ) -> CompiledStateGraph:
        """Compiled graph registered with the LangGraph host.

        ``middleware`` gives background runs the same context controllers as
        interactive agents — tool-result offload, compaction — with
        ``extra_tools`` (fresh ctx_* readback instances per graph) riding along.
        Subclasses can still override for a different prompt/recursion
        limit/tool subset.

        No checkpointer is passed here: LangGraph API injects its own
        checkpointer at runtime, and embedding one causes a ValueError at
        graph load time.
        """
        return self._graph(model, middleware=middleware or (), extra_tools=extra_tools or ())
