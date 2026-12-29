"""Which model each task uses, and the built models to run it on.

:class:`TaskModels` is the one place that answers "which model does this task
use?" (tasks: :mod:`yuyutsava.llm.tasks`):

* **from ``models.toml``** when it exists — the task's own entry under
  ``[tasks]``; for a named subagent, ``subagent.<name>``, then ``subagent``; and
  ``defaults.model`` for any task without one. It is read through a
  :class:`~yuyutsava.llm.config.watch.ConfigSource`, so an edit is in use from the
  next call.
* **from the environment** (``LLM_PROVIDER`` and its role prefixes) for a process
  that has no ``models.toml`` — until the environment cutover (design §7, M7).

A ``models.toml`` that exists but has never loaded is an error, not a reason to
fall back to the environment: falling back would run a model its owner did not
choose, and hide why.

Built models are pooled per event loop — a model's async client binds to the
loop that first drives it (``quirks/loop_affinity``) — and keyed by the target,
the build options and the config generation, so an edit rebuilds what changed
and a call that asks again gets the same instance.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

from yuyutsava.aio import LoopLocal
from yuyutsava.llm.config.schema import ModelsConfig
from yuyutsava.llm.config.watch import ConfigSource, ConfigState
from yuyutsava.llm.factory import model_handle
from yuyutsava.llm.handle import ModelHandle
from yuyutsava.llm.media import accepts, learn_media
from yuyutsava.llm.providers.registry import provider_for
from yuyutsava.llm.settings import llm_settings_from_env
from yuyutsava.llm.target import ModelTarget, ProviderAccess, access_for, served_as, target_for
from yuyutsava.llm.tasks import SUBAGENT_PREFIX, env_role, is_task
from yuyutsava.llm.thinking import ThinkingLevel, known_thinking, learn_thinking

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

#: Provider types that say what thinking their models take.
_DESCRIBE_THEIR_MODELS = frozenset({"openrouter", "ollama"})

logger = logging.getLogger(__name__)

#: The temperature a model is built at only to read its window — any value would do;
#: this is the chat default, so the instance is the one a chat would get.
_WINDOW_TEMPERATURE = 0.1


def reference_for(config: ModelsConfig, task: str) -> str:
    """The model reference *task* resolves to in *config*."""
    if task in config.tasks:
        return config.tasks[task]
    if task.startswith(SUBAGENT_PREFIX) and "subagent" in config.tasks:
        return config.tasks["subagent"]
    return config.defaults.model


def references_in(config: ModelsConfig) -> list[str]:
    """Every model *config* names, once each: the aliases, the default, then the tasks'."""
    return list(dict.fromkeys([*config.models, config.defaults.model, *config.tasks.values()]))


def full_name(config: ModelsConfig, reference: str) -> str:
    """:attr:`ModelTarget.served_as` for *reference*, which may be an alias."""
    entry = config.models.get(reference)
    if entry is None:
        return reference
    return served_as(f"{entry.provider}/{entry.id}", config.providers[entry.provider], entry)


@dataclass(frozen=True)
class _BuildKey:
    generation: int
    target: ModelTarget
    temperature: float
    thinking: ThinkingLevel
    plain: bool


class TaskModels:
    """The model each task uses, from ``models.toml`` or the environment, built once per loop."""

    def __init__(self, source: ConfigSource | None = None) -> None:
        self._source = source
        self._pool: LoopLocal[dict[_BuildKey, ModelHandle]] = LoopLocal(dict)
        self._lock = threading.Lock()
        self._learning = False
        if source is not None:
            source.subscribe(self._forget_built_models)

    @property
    def origin(self) -> str:
        """Where the models come from now: ``models.toml`` or ``the environment``."""
        return "models.toml" if self._state().configured else "the environment"

    def target(self, task: str) -> ModelTarget:
        """The model *task* uses. No I/O on the ``models.toml`` route."""
        if not is_task(task):
            raise ValueError(f"{task!r} is not a task a model can be assigned to")
        state = self._state()
        if state.snapshot is not None:
            snapshot = state.snapshot
            return target_for(
                snapshot.config,
                reference_for(snapshot.config, task),
                secrets=snapshot.secrets,
                unavailable=snapshot.unavailable,
            )
        if state.problem is not None:
            raise state.problem
        return llm_settings_from_env(env_role(task))

    def resolve(self, reference: str) -> ModelTarget:
        """The model *reference* names in ``models.toml`` — an alias or ``<provider>/<model id>``.

        For a model chosen outside ``[tasks]``, such as one conversation's own.
        Raises :class:`KeyError` when ``models.toml`` has no such model or
        provider, and the config's problem when there is no usable
        ``models.toml`` to look in.
        """
        state = self._state()
        if state.snapshot is None:
            if state.problem is not None:
                raise state.problem
            raise KeyError(f"{reference!r} names a model in models.toml, and there is none")
        snapshot = state.snapshot
        return target_for(
            snapshot.config,
            reference,
            secrets=snapshot.secrets,
            unavailable=snapshot.unavailable,
        )

    @property
    def config(self) -> ModelsConfig | None:
        """``models.toml`` as last loaded; ``None`` on the environment route or before it loads."""
        snapshot = self._state().snapshot
        return snapshot.config if snapshot is not None else None

    def references(self) -> list[str]:
        """Every model ``models.toml`` names, once each; none on the environment route."""
        config = self.config
        if config is None:
            return []
        return references_in(config)

    def accesses(self) -> list[ProviderAccess]:
        """How to reach each provider in ``models.toml``."""
        snapshot = self._state().snapshot
        if snapshot is None:
            return []
        return [
            access_for(
                snapshot.config,
                name,
                secrets=snapshot.secrets,
                unavailable=snapshot.unavailable,
            )
            for name in snapshot.config.providers
        ]

    def reload(self) -> None:
        """Read ``models.toml`` again now — for a process that changed it and keeps no watcher."""
        if self._source is not None:
            self._source.reload()

    @property
    def generation(self) -> int:
        """Which load of ``models.toml`` is in use; ``0`` on the environment route."""
        return self._generation()

    def handle(
        self, task: str, *, temperature: float, thinking: ThinkingLevel | None = None
    ) -> ModelHandle:
        """*task*'s model for the running event loop, built on first use. Needs a running loop."""
        return self.pooled(self.target(task), temperature=temperature, thinking=thinking)

    def window(self, target: ModelTarget) -> int:
        """The input window for *target*'s model: its alias, its profile, its family.

        Read off a built model's profile — the pooled one on a running loop, a
        new one where no loop runs yet.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return model_handle(target).context_window
        return self.pooled(target, temperature=_WINDOW_TEMPERATURE).context_window

    def media(self, target: ModelTarget) -> frozenset[str]:
        """The kinds of file *target*'s model takes. Needs a running loop."""
        built = self.pooled(target, temperature=_WINDOW_TEMPERATURE).model
        return accepts(target, getattr(built, "profile", None))

    def pooled(
        self,
        target: ModelTarget,
        *,
        temperature: float,
        thinking: ThinkingLevel | None = None,
        plain: bool = False,
    ) -> ModelHandle:
        """*target*'s model for the running event loop, built on first use. Needs a running loop.

        One instance per level: a level is set when a model is built, so a chat that
        changes level moves to another instance, the same way it would change model.
        *thinking* left out is the level *target* thinks at unless told otherwise.
        *plain* sends nothing about thinking, which also holds for good once the
        model has refused what the map sends.
        """
        level = thinking if thinking is not None else target.thinking
        facts = known_thinking(target.provider, target.model)
        plain = plain or (facts is not None and facts.refused)
        key = _BuildKey(self._generation(), target, temperature, level, plain)
        built = self._pool.get()
        handle = built.get(key)
        if handle is None:
            handle = model_handle(target, temperature=temperature, thinking=level, plain=plain)
            built[key] = handle
        return handle

    def model(
        self, task: str, *, temperature: float, thinking: ThinkingLevel | None = None
    ) -> BaseChatModel:
        """:meth:`handle`'s model."""
        return self.handle(task, temperature=temperature, thinking=thinking).model

    def build(
        self, task: str, *, temperature: float, thinking: ThinkingLevel | None = None
    ) -> BaseChatModel:
        """A new model for *task*, for code that builds before any loop runs it."""
        return model_handle(self.target(task), temperature=temperature, thinking=thinking).model

    def learn_about_models(self) -> None:
        """Ask the providers that say what their models can do, from now on.

        That is what thinking each takes, and which files.

        Now and after every config change, on a thread of its own: it is a network
        call, and models are built on the event loop. The map answers until it lands.
        """
        self._learning = True
        threading.Thread(target=self._ask_providers, name="model-facts", daemon=True).start()

    def _ask_providers(self) -> None:
        for access in self.accesses():
            if access.type not in _DESCRIBE_THEIR_MODELS:
                continue
            try:
                found = provider_for(access).discover(access)
            except Exception:  # noqa: BLE001 — the map answers without it
                logger.debug("could not ask %s about its models", access.provider, exc_info=True)
                continue
            learn_thinking(
                access.provider, ((m.id, m.thinking) for m in found.models if m.thinking)
            )
            learn_media(
                access.provider, ((m.id, m.media) for m in found.models if m.media is not None)
            )

    def _state(self) -> ConfigState:
        return self._source.current() if self._source is not None else ConfigState()

    def _generation(self) -> int:
        snapshot = self._state().snapshot
        return snapshot.generation if snapshot is not None else 0

    def _forget_built_models(self, state: ConfigState) -> None:
        """A new config makes every built model stale; drop them so the next call rebuilds."""
        with self._lock:
            for built in self._pool.instances():
                built.clear()
        logger.info("models config changed (now from %s); models rebuild on next use", self.origin)
        if self._learning:
            self.learn_about_models()


__all__ = ["TaskModels", "full_name", "reference_for", "references_in"]
