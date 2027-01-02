"""What reaches a conversation while its agent is working, or while nobody talks to it.

Two things arrive on their own time: a message the user types before the agent is done,
and what a background task came back with. Both used to wait for the end of the turn, or
were never told to the agent at all. They go into the conversation's :class:`Inbox`, and
:class:`InboxPolicy` hands them to the model at its next step, so nothing has to be
stopped for the agent to hear something new.

An agent that is idle has no next step. A front that wants to start a turn then waits on
:meth:`Inbox.worth_a_turn`.

A message is only given once it is in the conversation's saved history. A turn that is
stopped right after the policy took one may never have saved it: :meth:`Inbox.settle`
puts it back.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection
from dataclasses import dataclass, field

from langchain_core.messages import BaseMessage

from yuyutsava.policy.base import Policy
from yuyutsava.policy.types import Arrivals, Turn


@dataclass(frozen=True)
class Arrival:
    """One thing the agent has yet to hear."""

    message: BaseMessage
    #: The user said it. Otherwise it is from a background task.
    said: bool = False
    #: Whether an idle agent should start a turn for it.
    wakes: bool = True


@dataclass
class _Box:
    waiting: list[Arrival] = field(default_factory=list)
    #: Handed to a turn that has not been settled yet.
    given: list[Arrival] = field(default_factory=list)
    news: asyncio.Event = field(default_factory=asyncio.Event)


class Inbox:
    """What each conversation has yet to hear, by thread id."""

    def __init__(self) -> None:
        self._boxes: dict[str, _Box] = {}
        self._listeners: list[Callable[[str, list[Arrival]], None]] = []

    def _box(self, thread_id: str) -> _Box:
        return self._boxes.setdefault(thread_id, _Box())

    def put(self, thread_id: str, arrival: Arrival) -> None:
        box = self._box(thread_id)
        box.waiting.append(arrival)
        if any(a.wakes for a in box.waiting):
            box.news.set()

    def take(self, thread_id: str) -> list[Arrival]:
        """Everything that is waiting: results first, so what the user said comes last."""
        box = self._boxes.get(thread_id)
        if box is None or not box.waiting:
            return []
        taken = sorted(box.waiting, key=lambda a: a.said)
        box.waiting.clear()
        box.news.clear()
        box.given.extend(taken)
        for listener in list(self._listeners):
            listener(thread_id, taken)
        return taken

    def settle(self, thread_id: str, saved: Collection[str]) -> None:
        """A turn is over: put back what it took and did not get to save."""
        box = self._boxes.get(thread_id)
        if box is None:
            return
        lost = [a for a in box.given if a.message.id not in saved]
        box.given.clear()
        for arrival in reversed(lost):
            box.waiting.insert(0, arrival)
        if any(a.wakes for a in box.waiting):
            box.news.set()

    def withdraw(self, thread_id: str, unwanted: Callable[[Arrival], bool]) -> None:
        """Take back what nobody has heard yet."""
        box = self._boxes.get(thread_id)
        if box is None:
            return
        box.waiting = [a for a in box.waiting if not unwanted(a)]
        if not any(a.wakes for a in box.waiting):
            box.news.clear()

    def has_given(self, thread_id: str) -> bool:
        box = self._boxes.get(thread_id)
        return bool(box and box.given)

    def waiting(self, thread_id: str) -> list[Arrival]:
        box = self._boxes.get(thread_id)
        return list(box.waiting) if box is not None else []

    async def worth_a_turn(self, thread_id: str) -> None:
        """Return once something is waiting that an idle agent should hear."""
        await self._box(thread_id).news.wait()

    def on_taken(self, listener: Callable[[str, list[Arrival]], None]) -> Callable[[], None]:
        """Call *listener* with what a turn just took. Returns how to stop."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)


class InboxPolicy(Policy):
    """Before each step of the model, tell it what arrived since the last one."""

    name = "InboxPolicy"

    def __init__(self, inbox: Inbox) -> None:
        super().__init__()
        self._inbox = inbox

    async def before_model(self, turn: Turn) -> Arrivals | None:
        taken = self._inbox.take(turn.thread_id) if turn.thread_id else []
        return Arrivals(tuple(a.message for a in taken)) if taken else None


__all__ = ["Arrival", "Inbox", "InboxPolicy"]
