"""Factory for the chat agent stack.

A single function builds everything a chat conversation needs: skill registry,
task runner, general-purpose subagent, and the compiled deepagent bundle. The
CLI REPL and the daemon's text and voice conversations build the same stack
through it, so it lives in ``core`` rather than in either front end.

Async (background) subagents are env-gated for v1: set ``YUYUTSAVA_ASYNC_SUBAGENTS=1``
to wire up an in-process ``AsyncSubagentHost`` + watcher + ``CliHitlBridge``.
``AgentBundle.async_host`` / ``async_task_mirror`` carry the live objects so
the REPL can drain bridge events and tear down on exit.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from yuyutsava.agents.general_purpose.agent import GeneralPurposeAgent
from yuyutsava.agents.task_runner.agent import TaskRunnerAgent
from yuyutsava.agents.tinker.subagent import make_tinker_subagent
from yuyutsava.config.execution import ExecutionSettings
from yuyutsava.config.search import SearchConfig
from yuyutsava.consent import ConsentRegistry
from yuyutsava.core.async_host import (
    Background,
    BackgroundStores,
    background_wanted,
    start_background,
)
from yuyutsava.core.deps import MasterDeps, StackWiring
from yuyutsava.core.engine import AgentBundle, build_cli_deepagent
from yuyutsava.core.model_choice import ModelChooser
from yuyutsava.core.stores import build_master_stores, standalone_board
from yuyutsava.llm.pricing import refresh_price_cache
from yuyutsava.llm.providers.registry import provider_for
from yuyutsava.llm.selection import TaskModels
from yuyutsava.llm.target import ModelTarget
from yuyutsava.mcp.loader import start_manager_for_workspace
from yuyutsava.policy.builtin.tool_permissions import PermissionsPolicy, PolicyEntry
from yuyutsava.skills.registry import SkillRegistry
from yuyutsava.storage.paths import WorkspaceLayout

logger = logging.getLogger("yuyutsava.core.agent_stack")


async def _refresh_prices(settings: ModelTarget) -> None:
    """Cache the active model's live price so the cost ledger is not $0.

    Fetched from the provider into ``~/.yuyutsava/model_prices.json`` (and so
    Langfuse prices it too). Off the loop, TTL-cached, never fatal.
    """
    try:
        live_price = provider_for(settings).live_price
        await asyncio.to_thread(refresh_price_cache, settings, live_price=live_price)
    except Exception:  # noqa: BLE001 — pricing must never block a stack build
        # refresh_price_cache handles its own failures; reaching here is a bug.
        logger.warning("price cache refresh failed; costs may show as unpriced", exc_info=True)


def _say_nothing(_text: str) -> None:
    return None


async def _abandon(start: asyncio.Task[Any]) -> None:
    """Cancel an MCP start the stack will not finish, stopping any manager it made."""
    start.cancel()
    try:
        manager = await start
    except (asyncio.CancelledError, Exception):  # noqa: BLE001 — already failing; cleanup only
        return
    if manager is not None:
        await manager.stop()


def refresh_when_tools_change(manager: Any, rebuild: Callable[[], Any]) -> Callable[[], Any]:
    """``bundle.refresh_agent``: a rebuilt agent once *manager*'s servers have changed, else None."""
    built_at = manager.generation

    def refresh() -> Any:
        nonlocal built_at
        if manager.generation == built_at:
            return None
        built_at = manager.generation
        return rebuild()

    return refresh


def stack_consent(wiring: StackWiring) -> Any:
    """The consent registry every gateway in this stack asks.

    Under the daemon it is the daemon's, so a grant made in a chat is persisted
    and seen by every surface. Standalone, a session-scoped registry of its own
    (no events store to persist PROJECT grants into).
    """
    return wiring.consent if wiring.consent is not None else ConsentRegistry()


def _general_purpose_agent(
    task_runner: TaskRunnerAgent,
    skill_registry: SkillRegistry,
    search_config: SearchConfig,
    memory_store: Any | None,
    skill_store: Any | None,
    visual_store: Any,
) -> GeneralPurposeAgent:
    """The general-purpose subagent, on the stack's shared gateway.

    Passing it makes deepagents name-match-override its built-in
    general-purpose with our tighter prompt and lazy tool discovery.
    """
    return GeneralPurposeAgent(
        task_runner=task_runner,
        skill_registry=skill_registry,
        can_write_skills=True,
        search_config=search_config,
        memory_store=memory_store,
        skill_store=skill_store,
        visual_store=visual_store,
    )


def gateway_policy(wiring: StackWiring, *, permission_check: bool) -> Any:
    """The policy every gateway in this stack asks before it asks the user.

    The daemon's when it hands one over. Standalone there is none, unless the user
    switched the questions off: then everything that would ask is approved. What
    never asks stays refused (system paths), and an admin command still asks.
    """
    if wiring.policy is not None or permission_check:
        return wiring.policy
    return PermissionsPolicy([PolicyEntry("*", "auto_approve")])


async def build_agent_stack(
    workspace: Path,
    settings: ModelTarget,
    *,
    execution: ExecutionSettings,
    bash_timeout_sec: int,
    permission_check: bool,
    search_config: SearchConfig,
    checkpointer: BaseCheckpointSaver,
    wiring: StackWiring | None = None,
    front: str = "app",
) -> AgentBundle:
    """Build the conversational deepagent + its subagent stack.

    ``wiring`` is what the daemon supplies (see :class:`StackWiring`); absent,
    this is the standalone CLI. Without an ``mcp_manager`` the stack starts its
    OWN from the merged global + workspace ``mcp_config.json`` (``None`` when
    nothing is configured) and hands it to the bundle, which stops it in
    ``aclose``. ``usage_store`` / ``budget_tokens`` attach the UsagePolicy /
    BudgetPolicy pair; ``prefs_store`` adds the per-turn USER PREFERENCES
    injector; ``cap_enforcer`` rate-caps ws_* searches.

    The CLI REPL and the daemon-hosted text/voice conversations build this same
    stack (see :class:`yuyutsava.conversation.ConversationService`). With
    background subagents on, it also owns or attaches to the background host
    (:func:`yuyutsava.core.async_host.start_background`).
    """
    wiring = wiring or StackWiring()
    mcp_manager = wiring.mcp_manager
    usage_store = wiring.usage_store
    progress = wiring.progress or _say_nothing
    # MCP: the daemon passes its manager; standalone, start our own from the
    # merged global + workspace config (None when nothing is configured), first
    # and alongside everything else. The bundle owns — and stops — only the one
    # started here. An interactive chat does not wait for its servers at all.
    mcp_start = (
        asyncio.create_task(
            start_manager_for_workspace(
                workspace,
                factory=wiring.mcp_manager_factory,
                wait=not wiring.mcp_in_background,
            ),
            name="mcp-manager",
        )
        if mcp_manager is None
        else None
    )
    # Every per-workspace path (sandbox, outputs, skills, scratch) comes from
    # the one layout helper; the explicit --sandbox-dir/--output-dir overrides
    # ride through it rather than around it.
    layout = WorkspaceLayout.for_workspace(
        workspace,
        sandbox_override=execution.local.sandbox_dir,
        outputs_override=execution.local.output_dir,
    )
    skill_registry = SkillRegistry(workspace_dir=layout.skills)
    # CLI chat threads are the longest-lived in the system, so offload and
    # compaction are always on and memory defaults ON (YUYUTSAVA_MEMORY_ENABLED=0
    # still disables it).
    models = wiring.models or TaskModels()
    progress("Opening your saved conversations…")
    try:
        stores = await build_master_stores("cli", skill_registry, models=models, chat=settings)
    except BaseException:
        if mcp_start is not None:
            await _abandon(mcp_start)
        raise
    memory_store, skill_store = stores.memory_store, stores.skill_store
    pg_pool, embedder = stores.pg_pool, stores.embedder

    # Token accounting. The daemon passes its own store; standalone, build one,
    # or a CLI session writes no llm_usage rows at all. The rows are the same
    # table the daemon writes, so /usage and the daemon's ledger agree.
    if usage_store is None:
        usage_store = stores.factory.usage()

    # The daemon's visual store when it hands one over; standalone, the
    # factory's — Postgres with a pool, so a chart made in the CLI lands where
    # the app reads it, not in a SQLite file the app never opens.
    visual_store = (
        wiring.visual_store if wiring.visual_store is not None else stores.factory.visuals()
    )
    # The daemon's board (routed store, boot-synced note index) when it hands
    # one over; standalone, the stack's own.
    board = wiring.board if wiring.board is not None else standalone_board(stores)
    await _refresh_prices(settings)

    # Materialize <ws>/.yuyutsava (sync mkdir → off-loop; see storage.paths).
    # Idempotent, so the daemon's ConversationManager building this same stack
    # lazily is harmless.
    await asyncio.to_thread(layout.ensure)
    consent = stack_consent(wiring)
    policy = gateway_policy(wiring, permission_check=permission_check)
    # One gateway for the master and its general-purpose subagent: they share
    # its zones, policy, consent and — in docker mode — its container.
    task_runner = TaskRunnerAgent(
        workspace_root=workspace,
        sandbox_root=layout.sandbox,
        policy=policy,
        consent=consent,
    )
    general_purpose = _general_purpose_agent(
        task_runner, skill_registry, search_config, memory_store, skill_store, visual_store
    )

    owned_mcp = None
    if mcp_start is not None:
        owned_mcp = await mcp_start
        mcp_manager = owned_mcp

    background = Background()
    if await background_wanted(wiring.task_mirror):
        # The background TinkerAgent rides along as an async-only peer so the
        # conversational master can delegate "tinker on card X in the
        # background" — async-only: interactive tinkering has its own per-card
        # bundle. It gets the same MCP manager as the master (scope "tinker");
        # its graph runs on the host's loop, and mcp/tool_adapter marshals
        # calls back to the manager's loop.
        tinker_sub = make_tinker_subagent(
            skill_registry=skill_registry,
            search_config=search_config,
            memory_store=memory_store,
            skill_store=skill_store,
            mcp_manager=mcp_manager,
            policy=policy,
            consent=consent,
            board=board,
            visual_store=visual_store,
        )
        progress("Starting the background helper…")
        background = await start_background(
            settings,
            checkpointer,
            [general_purpose, tinker_sub],
            BackgroundStores(
                artifact_store=stores.context.artifacts,
                context_settings=stores.context_settings,
                summary_store=stores.context.summaries,
                memory_store=memory_store,
            ),
            models,
            mirror=wiring.task_mirror,
        )
        if background.host is not None:
            logger.info(
                "CLI async host: owner @ %s graphs=%s",
                background.host_url,
                background.host.graph_ids,
            )
        else:
            logger.info("CLI async host: attached to running owner @ %s", background.host_url)

    def build(sandbox: Any | None = None) -> AgentBundle:
        return build_cli_deepagent(
            workspace,
            settings,
            deps=MasterDeps(
                bash_timeout_sec=bash_timeout_sec,
                permission_check=permission_check,
                search_config=search_config,
                checkpointer=checkpointer,
                subagents=[general_purpose, *(wiring.extra_subagents or [])],
                async_subagents=background.subagents,
                async_host_url=background.host_url,
                async_task_mirror=background.mirror,
                async_host=background.host,
                async_host_attachment=background.attachment,
                artifact_store=stores.context.artifacts,
                summary_store=stores.context.summaries,
                memory_store=memory_store,
                transcript_store=stores.context.transcripts,
                context_settings=stores.context_settings,
                compaction_model=stores.compaction_model,
                model_chooser=ModelChooser(models, wiring.sessions),
                skill_store=skill_store,
                # Recall of this conversation's own earlier turns.
                transcript_index=stores.context.transcript_index,
                mcp_tools=(mcp_manager.tools_for("cli") if mcp_manager is not None else None),
                mcp_connectors=(
                    mcp_manager.connectors_block("cli") if mcp_manager is not None else ""
                ),
                cap_enforcer=wiring.cap_enforcer,
                budget_tokens=wiring.budget_tokens,
                usage_store=usage_store,
                prefs_store=wiring.prefs_store,
                runtime_settings=wiring.runtime_settings,
                extra_tools=wiring.extra_tools,
                task_runner=task_runner,
                board=board,
                visual_store=visual_store,
                sandbox=sandbox,
            ),
            execution_mode=execution.mode,
            docker_settings=execution.docker,
            local_settings=execution.local,
            front=front,
        )

    progress("Getting the agent ready…")
    bundle = build()
    if owned_mcp is not None and wiring.mcp_in_background:
        # A server that comes up after the chat opened: its tools join from the
        # next message, through every route the agent has to them — the tool
        # list, tool_search, the connectors block, the in-turn subagents.
        bundle.refresh_agent = refresh_when_tools_change(
            owned_mcp, lambda: build(bundle.sandbox).agent
        )
    # Hand the CLI-owned pool + embedder (+ MCP manager, when this stack started
    # one) to the bundle so teardown closes them.
    bundle.pg_pool = pg_pool
    bundle.embedder = embedder
    bundle.background_writers.append(stores.context.transcript_index)
    bundle.mcp_manager = owned_mcp
    # Not owned (nothing to close) — exposed so the front can report what the
    # turn cost, reading the same rows the graph just wrote.
    bundle.usage_store = usage_store
    return bundle


# Back-compat alias: the stack is not CLI-only (the daemon hosts text + voice
# conversations on the same builder), but existing imports keep working.
