"""Which model a conversation's turn of one task runs on: its own choice, else the task's.

In order: the session's own choice (``Session.models``) — its model for the
master, the subagent's for a subagent — then the task's model in ``models.toml``
(:class:`~yuyutsava.llm.selection.TaskModels`). A choice naming a model that is
not in ``models.toml`` (removed since it was chosen) is reported and skipped, so
the conversation carries on with the task's model rather than stopping.

The switch that asks this when a turn starts is
:class:`yuyutsava.llm.switch.ModelSwitchMiddleware`; the two meet here, in the
composition layer, because the choice lives in the session store and the switch
sits below storage.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from yuyutsava.llm.switch import THINKING_HEADER
from yuyutsava.llm.tasks import SUBAGENT_PREFIX
from yuyutsava.llm.thinking import ThinkingLevel, level_named
from yuyutsava.policy.builtin.voice_style import is_voice_turn
from yuyutsava.ports.models import TaskModelSource
from yuyutsava.run_context import run_setting
from yuyutsava.storage.models import ModelChoice
from yuyutsava.storage.sessions.store import SessionNotFound, SessionStore

logger = logging.getLogger("yuyutsava.core.model_choice")


class ModelChooser:
    """Which model a conversation's turn of one task runs on: its own choice, else the task's.

    Shared by every agent of a stack; it keeps no state of its own.
    """

    def __init__(self, models: TaskModelSource, sessions: SessionStore | None = None) -> None:
        self.models = models
        self._sessions = sessions

    async def choose(self, thread_id: str, task: str) -> Any:
        """The target *task*'s turn on *thread_id* should run on (a ``ModelTarget``)."""
        reference = await self._chosen(thread_id, task)
        if reference:
            try:
                return self.models.resolve(reference)
            except (KeyError, ValueError) as exc:
                logger.warning(
                    "conversation %s chose model %r, which models.toml does not have (%s); "
                    "using the %s task's model",
                    thread_id,
                    reference,
                    exc,
                    task,
                )
        return self.models.target(task)

    async def thinking(self, thread_id: str, task: str, target: Any) -> ThinkingLevel:
        """How hard *task*'s turn thinks: the session's level, else *target*'s.

        One level covers a chat and the helpers it starts. Voice stays Off: a person
        is waiting to hear something.
        """
        if is_voice_turn():
            return ThinkingLevel.OFF
        choice = await self._choice(thread_id)
        return level_named(choice.thinking) or target.thinking

    async def remember(self, thread_id: str, task: str, reference: str) -> None:
        """Keep *reference* as the conversation's own choice for *task*."""
        if self._sessions is None:
            return
        try:
            choice = (await self._sessions.get(thread_id)).models
            if task.startswith(SUBAGENT_PREFIX):
                own = {**dict(choice.subagents), task.removeprefix(SUBAGENT_PREFIX): reference}
                choice = replace(choice, subagents=tuple(sorted(own.items())))
            else:
                choice = replace(choice, model=reference)
            await self._sessions.set_model_choice(thread_id, choice)
        except SessionNotFound:
            return
        except Exception:  # noqa: BLE001 — the answer has arrived; only the next turn asks again
            logger.exception("could not keep conversation %s's model choice", thread_id)

    async def _chosen(self, thread_id: str, task: str) -> str:
        """The reference the session chose for *task*, or ``""`` to follow the task."""
        choice = await self._choice(thread_id)
        if task.startswith(SUBAGENT_PREFIX):
            return choice.for_subagent(task.removeprefix(SUBAGENT_PREFIX))
        return choice.model

    async def _choice(self, thread_id: str) -> ModelChoice:
        """What the session chose; nothing, for a thread with no session."""
        if self._sessions is None or not thread_id:
            return ModelChoice()
        try:
            return (await self._sessions.get(thread_id)).models
        except SessionNotFound:
            return ModelChoice()  # an orchestrator task's thread has no session
        except Exception:  # noqa: BLE001 — a failed lookup falls back to the task, said aloud
            logger.exception("could not read conversation %s's model choice", thread_id)
            return ModelChoice()


class BackgroundChooser:
    """A background task's turn: the host's model, thinking as the chat that started it.

    The host may be another process, on another loop, so it reads nothing from the
    session store. The level comes with the task, as a header on its run.
    """

    def __init__(self, models: TaskModelSource, target: Any) -> None:
        self.models = models
        self._target = target

    async def choose(self, thread_id: str, task: str) -> Any:
        return self._target

    async def thinking(self, thread_id: str, task: str, target: Any) -> ThinkingLevel:
        return level_named(run_setting(THINKING_HEADER)) or target.thinking

    async def remember(self, thread_id: str, task: str, reference: str) -> None:
        """Nothing to keep: one task is one turn, and the host's model serves them all."""


__all__ = ["BackgroundChooser", "ModelChooser"]
