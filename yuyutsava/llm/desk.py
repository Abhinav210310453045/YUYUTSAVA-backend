"""Where a failed model call finds the person watching it, and hears back from them.

A model fails deep inside a turn, in code that has no route to a screen. So whoever
runs a turn someone is watching says so here (:meth:`Desk.attended`), with a way to
tell them things. :mod:`yuyutsava.llm.rescue` then puts a :class:`Case` on that
screen, and the app's button or the terminal's typed line comes back through
:meth:`Desk.answer`.

A turn nobody is watching has no seat here. That is how a background task is told
apart from a chat: it waits by itself, and has no one to ask.

One case at a time per conversation, so one prompt at a time on screen, however many
helpers are working at once.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from yuyutsava.llm.failures import Words
from yuyutsava.llm.suggest import Suggestion
from yuyutsava.llm.trouble import Trouble

logger = logging.getLogger("yuyutsava.llm.desk")

#: Puts a case, as :meth:`Case.wire` describes it, on every screen showing the chat.
Tell = Callable[[dict[str, Any]], Awaitable[None]]


class Do(StrEnum):
    """What the user can say."""

    #: Carry on with another model.
    USE = "use"
    #: Keep trying this one, or try it again now if waiting alone wouldn't.
    KEEP = "keep"
    #: End the turn.
    STOP = "stop"


@dataclass(frozen=True)
class Answer:
    do: Do
    #: For :attr:`Do.USE`: the model, as a suggestion named it.
    model: str = ""


class State(StrEnum):
    """What the prompt is showing."""

    ASKING = "asking"
    #: The user chose to keep trying, so it takes one line.
    TRYING = "trying"
    #: The user chose another model, and it hasn't answered yet.
    SWITCHING = "switching"
    OVER = "over"


class Case:
    """One prompt: a model that failed, what can be done, and what was chosen."""

    def __init__(self, tell: Tell) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.state = State.ASKING
        #: How it ended: ``answered``, ``switched``, ``stopped``, or ``ended`` with the turn.
        self.outcome = ""
        self.words = Words("", "")
        self.trouble: Trouble | None = None
        #: The model being asked, as ``models.toml`` names it, and as people do.
        self.model = ("", "")
        self.tries = 0
        #: When it is tried again by itself (epoch seconds); ``None`` while a try is under
        #: way, or when none is planned.
        self.next_try: float | None = None
        self.trying = False
        self.suggestions: list[Suggestion] = []
        #: More suggestions may still come.
        self.searching = False
        self._tell = tell
        self._loop = asyncio.get_running_loop()
        self._answers: asyncio.Queue[Answer] = asyncio.Queue()

    def answer(self, answer: Answer) -> bool:
        """Take the user's *answer*, from any thread. False once the case is over."""
        if self.state is State.OVER:
            return False
        self._loop.call_soon_threadsafe(self._answers.put_nowait, answer)
        return True

    async def next_answer(self) -> Answer:
        return await self._answers.get()

    async def show(self) -> None:
        """Put the case on screen as it stands. A screen that can't is no reason to fail."""
        try:
            await self._tell(self.wire())
        except Exception:  # noqa: BLE001 — the model may still answer without it
            logger.debug("could not show a model's trouble", exc_info=True)

    async def close(self, outcome: str) -> None:
        self.state, self.outcome = State.OVER, outcome
        self.next_try, self.trying, self.searching = None, False, False
        await self.show()

    def wire(self) -> dict[str, Any]:
        """The case as the app and the terminal read it."""
        reference, label = self.model
        return {
            "case": self.id,
            "state": self.state.value,
            "outcome": self.outcome,
            "kind": self.trouble.kind.value if self.trouble else "",
            "title": self.words.title,
            "text": self.words.text,
            "model": {"ref": reference, "label": label},
            "can_wait": bool(self.trouble and self.trouble.clears),
            "tries": self.tries,
            "next_try": self.next_try,
            "trying": self.trying,
            "suggestions": [each.wire() for each in self.suggestions],
            "searching": self.searching,
        }


class Seat:
    """One turn that someone is watching, for as long as it runs."""

    def __init__(self, tell: Tell) -> None:
        self.tell = tell
        #: Held while a case is open.
        self.prompting = asyncio.Lock()
        self.case: Case | None = None
        #: Models the user has replaced this turn, so its helpers don't ask again.
        self.instead: dict[str, str] = {}
        #: Set once the user has said stop: a helper's failure is handed to the agent
        #: that called it, which must not carry on either.
        self.stopped: Words | None = None
        self._broke_off: set[str] = set()

    def broke_off(self, agent: str) -> None:
        """*agent*'s reply stopped partway, after some of it was shown."""
        self._broke_off.add(agent)

    def starts_over(self, agent: str) -> bool:
        """Whether *agent*'s next reply replaces one that broke off. Asked once per reply."""
        if agent not in self._broke_off:
            return False
        self._broke_off.discard(agent)
        return True


class Desk:
    """Every watched turn in this process, by conversation."""

    def __init__(self) -> None:
        self._seats: dict[str, Seat] = {}

    @contextlib.contextmanager
    def attended(self, thread_id: str, tell: Tell) -> Iterator[Seat]:
        """Someone is watching *thread_id*'s turn for the length of the block."""
        seat = self._seats[thread_id] = Seat(tell)
        try:
            yield seat
        finally:
            if self._seats.get(thread_id) is seat:
                del self._seats[thread_id]

    def seat(self, thread_id: str) -> Seat | None:
        return self._seats.get(thread_id)

    def answer(self, thread_id: str, case: str, answer: Answer) -> bool:
        """Hand the user's *answer* to the case it was given for. False if that is over."""
        seat = self._seats.get(thread_id)
        if seat is None or seat.case is None or seat.case.id != case:
            return False
        return seat.case.answer(answer)


_desk = Desk()


def model_desk() -> Desk:
    """This process's desk."""
    return _desk


__all__ = ["Answer", "Case", "Desk", "Do", "Seat", "State", "Tell", "model_desk"]
