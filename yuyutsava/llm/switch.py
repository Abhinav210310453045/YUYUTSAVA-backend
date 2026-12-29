"""Each turn runs on the model its conversation uses now — chosen once, kept for the turn.

A conversation's model can change while the agent graph that serves it lives
on: an edit to ``models.toml``, or ``/model`` and the app's model picker, which
record a choice on the session. The graph is never rebuilt for it.
:class:`ModelSwitchMiddleware` sets the model on each call instead
(``ModelRequest.override(model=…)``; the agent factory binds the tools to
whatever model the request carries — pinned by
``test/framework_contract/test_model_switch_contract.py``).

## Pinned per turn

The model is chosen when a turn starts — when new input arrives — and every call
of that turn uses it, including after an approval pause. A switch applies from
the next turn, never inside a tool loop: Anthropic requires the thinking block
of the turn in progress to go back to the model that wrote it, and Gemini 3 its
thought signature.

One thing moves a turn that has started: its model failed, and the user picked
another (below). There the thinking that cannot follow is left out, and the new
model is asked nothing about thinking until the next turn.

## When the model fails

If someone is watching the turn (:mod:`yuyutsava.llm.desk`), they are asked, while
the same model is tried again (:mod:`yuyutsava.llm.rescue`). If nobody is, the call
waits out a busy spell by itself and then fails. Either way, what answered and what
didn't is written down (:mod:`yuyutsava.llm.health`), so a suggestion can be one that
worked.

## How the model is chosen

By a :class:`Chooser` — in the running system
:class:`yuyutsava.core.model_choice.ModelChooser`: the conversation's own
choice, else the task's model in ``models.toml``.

## How hard it thinks

A level is chosen with the model, and pinned with it, because Claude silently stops
thinking when its settings change inside a tool loop. Each level is its own built
model, so changing level takes the same path as changing model, on every provider.
There is no shortcut for the model a graph was built with.

If a provider refuses what the map sent, the call is tried once with nothing about
thinking. Only if that works is the refusal remembered, because a bad request can
mention thinking in passing. The reply carries :data:`THINKING_REFUSED`, which is
how the user hears of it: this layer has no route to them, and the stream does.

## Who wrote each turn

Every answer is stamped with the reference of the model that wrote it, and
the history each call sends is shaped for its reader
(:mod:`yuyutsava.llm.quirks.history_portable`): the reader's own turns go as
written, every other model's as text and tool calls.

## Why middleware and not a policy

A :class:`~yuyutsava.policy.base.Policy` revises a call through
:class:`~yuyutsava.policy.types.ModelCall`, which carries prompt and tool edits
and deliberately no framework types (ADR-004 keeps the policy package to one
``AgentMiddleware``, the adapter). Choosing the model object and reshaping
assistant messages are the framework's own currency — model plumbing, so it
lives with the models. It is not a policy adapter, so
``collapse_policy_adapters`` leaves it where it is put: first among this
system's middleware, so every later hook sees the chosen model.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately

from yuyutsava.llm.desk import model_desk
from yuyutsava.llm.failures import ModelGaveUp, failure_of, refuses_thinking
from yuyutsava.llm.handle import ModelHandle
from yuyutsava.llm.health import ModelHealth
from yuyutsava.llm.media import accepts, limits
from yuyutsava.llm.quirks.attached_files import file_tokens, has_files, with_files
from yuyutsava.llm.quirks.history_portable import THINKING_REFUSED, for_reader, stamped
from yuyutsava.llm.quirks.retrying import LONG, patience
from yuyutsava.llm.rescue import Calls, Rescue
from yuyutsava.llm.suggest import Need, Suggester
from yuyutsava.llm.thinking import ThinkingLevel, refused_thinking
from yuyutsava.llm.trouble import Kind, read_trouble
from yuyutsava.ports.models import TaskModelSource
from yuyutsava.run_context import agent_position, run_setting, thread_id_from_runtime

logger = logging.getLogger("yuyutsava.llm.switch")


#: The header a background task learns its chat's level from: deepagents starts one
#: with no config of its own, but reads its headers afresh each time.
THINKING_HEADER = "x-yuyutsava-thinking"
#: The header that moves a background task to another model, when the user asks for
#: one after its own stopped answering. Holds a ``models.toml`` reference.
MODEL_HEADER = "x-yuyutsava-model"

#: Each conversation's current level, for :class:`TurnThinkingHeader`.
_turn_levels: OrderedDict[str, ThinkingLevel] = OrderedDict()


class TurnThinkingHeader(Mapping[str, str]):
    """A background spec's ``headers``: the level of the turn that is starting the task.

    Read when the start tool runs, inside the turn that called it, so one spec serves
    every chat. deepagents keeps a client per distinct headers.
    """

    def _headers(self) -> dict[str, str]:
        level = _turn_levels.get(thread_id_from_runtime(default=""))
        return {THINKING_HEADER: level.value} if level is not None else {}

    def __getitem__(self, name: str) -> str:
        return self._headers()[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._headers())

    def __len__(self) -> int:
        return len(self._headers())


class Chooser(Protocol):
    """What the switch asks when a turn starts."""

    #: Where the chosen model is built (``TaskModels``).
    models: TaskModelSource

    async def choose(self, thread_id: str, task: str) -> Any:
        """The target *task*'s turn on *thread_id* runs on (a ``ModelTarget``)."""
        ...

    async def thinking(self, thread_id: str, task: str, target: Any) -> ThinkingLevel:
        """How hard *task*'s turn on *thread_id* thinks, on *target*."""
        ...

    async def remember(self, thread_id: str, task: str, reference: str) -> None:
        """The user moved *task* on *thread_id* to the model *reference* names."""
        ...


@dataclass(frozen=True)
class _Pin:
    """One turn's model and level, decided when the turn starts."""

    target: Any  # yuyutsava.llm.target.ModelTarget
    level: ThinkingLevel
    #: The model serving the turn. Settled when the turn starts, so a reload
    #: mid-turn cannot swap even an identical model.
    handle: ModelHandle


#: Failures that are about the message rather than the model, and say nothing of it.
_ABOUT_THE_MESSAGE = frozenset({Kind.TOO_LONG, Kind.REJECTED})

#: Conversations whose turn pins one agent keeps. A pin outlives its turn so an
#: approval pause resumes on the same model; past this many, the least recent
#: goes, and a turn resumed after that is chosen afresh.
_PINS_KEPT = 512


async def _with_attached(messages: list[Any], pin: _Pin) -> list[Any]:
    """*messages* with the files *pin*'s model can see (:mod:`~.quirks.attached_files`)."""
    if not has_files(messages):
        return messages
    target = pin.target
    return await asyncio.to_thread(
        with_files,
        messages,
        kinds=accepts(target, getattr(pin.handle.model, "profile", None)),
        limits=limits(target),
        provider_type=target.type,
    )


class ModelSwitchMiddleware(AgentMiddleware):  # type: ignore[misc]
    """Run each model call on the model pinned for its turn, with history shaped for it.

    *built* is the target the graph's model was built from. While a turn's pin
    is that target and ``models.toml`` has not been reloaded since, the call
    keeps the graph's own model; otherwise it runs on the pinned target's model,
    built once per event loop by :class:`~yuyutsava.llm.selection.TaskModels`,
    and *retarget_prompt* rewrites the system prompt's model-specific parts from
    the graph's model to it (``core/harness.retarget_prompt``). *health* is where it
    notes which models answer.
    """

    name = "ModelSwitch"

    def __init__(
        self,
        chooser: Chooser,
        *,
        task: str,
        built: Any,
        temperature: float,
        retarget_prompt: Callable[[Any, Any, Any], Any] | None = None,
        health: ModelHealth | None = None,
    ) -> None:
        super().__init__()
        self._chooser = chooser
        self._retarget_prompt = retarget_prompt
        self._task = task
        self._built = built
        self._built_generation = chooser.models.generation
        self._temperature = temperature
        self._pins: OrderedDict[str, _Pin] = OrderedDict()
        self._health = health or ModelHealth()
        self._suggester = Suggester(chooser.models, self._health)

    def active(self, thread_id: str) -> ModelHandle | None:
        """The model *thread_id*'s current turn runs on; ``None`` before a turn starts.

        What the context and usage hooks ask, so they measure the model in use.
        """
        pin = self._pins.get(thread_id)
        return pin.handle if pin is not None else None

    async def abefore_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """A turn starts: choose its model. Not run when a paused turn resumes."""
        await self._begin(thread_id_from_runtime(default=""))
        return None

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        thread_id = thread_id_from_runtime(default="")
        # No pin: the turn started before this process did (an approval resumed
        # after a restart). Choose now; the turn keeps it from here.
        pin = self._pins.get(thread_id) or await self._begin(thread_id)

        async def make(on: _Pin) -> Any:
            return await self._call(request, handler, thread_id, on)

        seat = model_desk().seat(thread_id)
        if seat is None:
            with patience(LONG):
                return await make(pin)
        calls = Calls(
            make=make,
            move=lambda on, reference: self._moved(request, thread_id, on, reference),
            remember=lambda reference: self._chooser.remember(thread_id, self._task, reference),
            need=lambda on, trouble: Need(
                on.target,
                trouble,
                tokens=count_tokens_approximately(request.messages) + file_tokens(request.messages),
                window=on.handle.context_window,
            ),
            suggester=self._suggester,
        )
        agent = agent_position(run_setting("checkpoint_ns"))
        return await Rescue(seat, calls, pin, agent=agent).run()

    async def _call(
        self, request: Any, handler: Callable[[Any], Awaitable[Any]], thread_id: str, pin: _Pin
    ) -> Any:
        """One call on *pin*'s model, and a note of whether it answered."""
        reference = pin.target.served_as
        try:
            response = await self._answer(request, handler, thread_id, pin)
        except Exception as exc:
            trouble = read_trouble(exc)
            if trouble is not None and trouble.kind not in _ABOUT_THE_MESSAGE:
                await self._health.failed(reference, trouble)
            raise
        await self._health.worked(reference)
        return response

    def _moved(self, request: Any, thread_id: str, pin: _Pin, reference: str) -> _Pin:
        """The turn carried on by the model *reference* names."""
        target = self._chooser.models.resolve(reference)
        # Partway through its tools, a turn has no thinking of the new model's own to
        # show it, and Claude refuses to think from there.
        plain = bool(request.messages) and isinstance(request.messages[-1], ToolMessage)
        handle = self._chooser.models.pooled(
            target, temperature=self._temperature, thinking=pin.level, plain=plain
        )
        moved = self._pins[thread_id] = _Pin(target, pin.level, handle)
        return moved

    async def _answer(
        self, request: Any, handler: Callable[[Any], Awaitable[Any]], thread_id: str, pin: _Pin
    ) -> Any:
        """The model's answer; without thinking, if it refused what it was sent about that."""
        reference = pin.target.reference
        messages = await _with_attached(for_reader(request.messages, reference), pin)
        try:
            response = await handler(self._on_model(request, messages, pin.handle))
        except Exception as exc:
            if not pin.handle.thinking.thinks or not refuses_thinking(exc):
                raise
            logger.warning("%s refused its thinking settings: %s", pin.target.reference, exc)
            plain = self._chooser.models.pooled(
                pin.target, temperature=self._temperature, thinking=pin.level, plain=True
            )
            response = await handler(self._on_model(request, messages, plain))
            target = pin.target
            refused_thinking(target.provider, target.model)
            self._pins[thread_id] = _Pin(target, pin.level, plain)
            return _stamp(response, reference, {THINKING_REFUSED: True})
        return _stamp(response, reference)

    def _on_model(self, request: Any, messages: list[Any], handle: ModelHandle) -> Any:
        """*request* for *handle*'s model, with history shaped for it."""
        changes: dict[str, Any] = {"messages": messages, "model": handle.model}
        if self._retarget_prompt is not None:
            changes["system_message"] = self._retarget_prompt(
                request.system_message, request.model, handle.model
            )
        return request.override(**changes)

    async def _begin(self, thread_id: str) -> _Pin:
        target = await self._chooser.choose(thread_id, self._task)
        level = await self._chooser.thinking(thread_id, self._task, target)
        handle = self._chooser.models.pooled(target, temperature=self._temperature, thinking=level)
        pin = self._pins[thread_id] = _Pin(target, level, handle)
        logger.debug("%s turn on %s: %s at %s", self._task, thread_id, target.reference, level)
        self._pins.move_to_end(thread_id)
        while len(self._pins) > _PINS_KEPT:
            self._pins.popitem(last=False)
        _turn_levels[thread_id] = level
        _turn_levels.move_to_end(thread_id)
        while len(_turn_levels) > _PINS_KEPT:
            _turn_levels.popitem(last=False)
        return pin


class BackgroundSwitchMiddleware(ModelSwitchMiddleware):
    """The switch for a task nobody is watching.

    It waits out a busy spell by itself. When that isn't enough, the reason is all
    anyone will read of the failure, so it is one a person can read; and the user can
    have the task carry on from where it stopped, on another model if they name one.
    """

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        thread_id = thread_id_from_runtime(default="")
        pin = self._pins.get(thread_id) or await self._begin(thread_id)
        wanted = run_setting(MODEL_HEADER)
        if wanted and self._chooser.models.resolve(wanted).served_as != pin.target.served_as:
            self._moved(request, thread_id, pin, wanted)
        try:
            return await super().awrap_model_call(request, handler)
        except ModelGaveUp:
            raise
        except Exception as exc:
            trouble = read_trouble(exc)
            if trouble is None:
                raise
            raise ModelGaveUp(failure_of(self._pins[thread_id].target, trouble)) from exc


def _stamp(response: Any, reference: str, note: dict[str, Any] | None = None) -> Any:
    """*response* with each answer naming the model that wrote it, and carrying *note*.

    A handler hands back a ``ModelResponse``, an ``ExtendedModelResponse``
    wrapping one, or — from a middleware that answers itself — an ``AIMessage``.
    """

    def signed(message: AIMessage) -> AIMessage:
        message = stamped(message, reference)
        if note:
            metadata = {**message.response_metadata, **note}
            return message.model_copy(update={"response_metadata": metadata})
        return message

    if isinstance(response, AIMessage):
        return signed(response)
    inner = getattr(response, "model_response", None)
    if inner is not None:
        response.model_response = _stamp(inner, reference, note)
        return response
    result = getattr(response, "result", None)
    if result is not None:
        response.result = [
            signed(message) if isinstance(message, AIMessage) else message for message in result
        ]
    return response


__all__ = [
    "MODEL_HEADER",
    "THINKING_HEADER",
    "BackgroundSwitchMiddleware",
    "Chooser",
    "ModelSwitchMiddleware",
    "TurnThinkingHeader",
]
