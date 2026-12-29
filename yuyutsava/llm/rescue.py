"""One model call that someone is watching, made until it is answered or they stop it.

A tiny hiccup is never shown: the call is tried twice, a second apart, and an answer
that breaks off partway is started over once. After that the user is asked at once, and while they decide the model they already chose is tried
again, waiting longer each time. Whichever comes first wins. If it answers, the prompt
goes away. If they pick another model, that one carries on the same call, so nothing
is sent twice and no finished step is repeated.

**Their model is never changed for them.** Only an answer moves the call to another,
and only once that one has replied is it kept for the conversation.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

from yuyutsava.llm.desk import Answer, Case, Do, Seat, State
from yuyutsava.llm.failures import ModelGaveUp, failure_of
from yuyutsava.llm.naming import model_label
from yuyutsava.llm.quirks.retrying import NONE, QUICK, Patience, patience, wait_before
from yuyutsava.llm.suggest import Need, Suggester
from yuyutsava.llm.trouble import Trouble, read_trouble

logger = logging.getLogger("yuyutsava.llm.rescue")

#: How long it is tried again by itself. The prompt stays after that.
_KEEP_TRYING_SEC = 600.0
#: Every other model is a picker away.
_OFFERED = 8
#: How long the prompt waits for its first suggestion, so it doesn't appear without one.
_FIRST_SUGGESTION_SEC = 0.7


class Pinned(Protocol):
    """A model a call can be made on (the switch's pin)."""

    target: Any  # yuyutsava.llm.target.ModelTarget


@dataclass(frozen=True)
class Calls:
    """What a rescue does to the call it is rescuing."""

    #: Make the call on a model.
    make: Callable[[Any], Awaitable[Any]]
    #: The same call moved to the model a reference names.
    move: Callable[[Any, str], Any]
    #: Keep that model for the conversation.
    remember: Callable[[str], Awaitable[None]]
    #: What a replacement must be able to do.
    need: Callable[[Any, Trouble], Need]
    suggester: Suggester


class _Attempt:
    """One try, running beside the prompt."""

    def __init__(self, make: Callable[[Any], Awaitable[Any]], pin: Any, how: Patience) -> None:
        #: Done when the first words arrive, long before a long answer is finished.
        self.began: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        #: Set once the prompt is gone. The words wait for it, or they would appear
        #: around the prompt they are the answer to.
        self._clear = asyncio.Event()
        self.task = asyncio.create_task(self._run(make, pin, how))

    async def _run(self, make: Callable[[Any], Awaitable[Any]], pin: Any, how: Patience) -> Any:
        with patience(replace(how, answering=self._answering)):
            return await make(pin)

    async def _answering(self) -> None:
        if not self.began.done():
            self.began.set_result(None)
        await self._clear.wait()

    def go_on(self) -> None:
        """Let the answer through."""
        self._clear.set()

    @property
    def failed(self) -> bool:
        return self.task.done() and not self.task.cancelled() and self.task.exception() is not None

    @property
    def answered(self) -> bool:
        return not self.failed and (self.began.done() or self.task.done())

    async def drop(self) -> None:
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self.task


class Rescue:
    """One watched call. *agent* is whose reply it is (``run_context.agent_position``)."""

    def __init__(self, seat: Seat, calls: Calls, pin: Pinned, *, agent: str = "") -> None:
        self._seat = seat
        self._calls = calls
        self._pin = pin
        self._agent = agent
        self._first = pin.target.reference
        #: The model the user picked, as they were offered it.
        self._picked = ""
        self._tries = 0
        self._keep_trying_until = 0.0
        #: An answer has broken off and been started over without asking.
        self._started_over = False
        self._attempt: _Attempt | None = None
        self._search: asyncio.Task[None] | None = None

    async def run(self) -> Any:
        if self._seat.stopped is not None:
            raise ModelGaveUp(self._seat.stopped)
        began = False

        async def answering() -> None:
            nonlocal began
            began = True

        try:
            with patience(replace(QUICK, answering=answering)):
                return await self._calls.make(self._pin)
        except Exception as exc:  # noqa: BLE001 — read below, and re-raised unless it is the model
            trouble = self._read(exc, began=began)
        self._keep_trying_until = time.time() + _KEEP_TRYING_SEC
        while True:
            quietly = began and trouble.clears and not self._started_over
            self._started_over = self._started_over or quietly
            attempt = await self._ask(trouble, quietly=quietly)
            try:
                return await attempt.task
            except Exception as exc:  # noqa: BLE001 — as above
                began = True
                trouble = self._read(exc, began=began)

    def _read(self, exc: Exception, *, began: bool) -> Trouble:
        trouble = read_trouble(exc)
        if trouble is None:
            raise exc
        if began:
            self._seat.broke_off(self._agent)
        return trouble

    # ─── one prompt, from its opening to an answer ───────────────────────

    async def _ask(self, trouble: Trouble, *, quietly: bool) -> _Attempt:
        """The attempt that is answering, once one is. *quietly*: try again before asking."""
        waited = self._seat.prompting.locked()
        async with self._seat.prompting:
            if self._seat.stopped is not None:
                raise ModelGaveUp(self._seat.stopped)
            instead = self._seat.instead.get(self._pin.target.reference, "")
            case = self._seat.case = Case(self._seat.tell)
            answering: _Attempt | None = None
            try:
                # Another part of this turn asked first; what it learned holds here too.
                if instead or waited or quietly:
                    if instead:
                        self._pin = self._calls.move(self._pin, instead)
                    self._attempt = _Attempt(self._calls.make, self._pin, QUICK)
                    await asyncio.wait(
                        {self._attempt.task, self._attempt.began},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if self._attempt.answered:
                        answering = self._attempt
                        return answering
                    trouble = self._failure()
                answering = await self._prompt(case, trouble)
                return answering
            finally:
                await self._leave(case, answering)

    async def _prompt(self, case: Case, trouble: Trouble) -> _Attempt:
        await self._fails(case, trouble)
        answer = asyncio.create_task(case.next_answer())
        try:
            while True:
                attempt = self._attempt
                under_way = {attempt.task, attempt.began} if attempt else set()
                done, _ = await asyncio.wait(
                    {answer, *under_way},
                    timeout=self._until_next_try(case),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if attempt is not None and attempt.answered:
                    await self._answers(case)
                    return attempt
                if answer in done:
                    said = answer.result()
                    answer = asyncio.create_task(case.next_answer())
                    await self._told(case, said)
                elif attempt is not None and attempt.failed:
                    await self._fails(case, self._failure())
                elif not done:
                    await self._try(case, NONE)
        finally:
            answer.cancel()

    async def _leave(self, case: Case, answering: _Attempt | None) -> None:
        """However the prompt ended: nothing it started is left running but the answer."""
        self._seat.case = None
        attempt, self._attempt = self._attempt, None
        if self._search is not None:
            self._search.cancel()
        if attempt is not None and attempt is not answering:
            await attempt.drop()
        if case.words.title and case.state is not State.OVER:
            await case.close("ended")
        if answering is not None:
            answering.go_on()

    # ─── what can happen to it ───────────────────────────────────────────

    async def _fails(self, case: Case, trouble: Trouble) -> None:
        """The model didn't answer: say so, and plan the next try if waiting can help."""
        target = self._pin.target
        is_news = case.trouble is None or case.trouble.kind is not trouble.kind
        is_news = is_news or case.state is State.SWITCHING
        case.trouble = trouble
        case.model = (target.reference, model_label(target.model))
        words = failure_of(target, trouble)
        case.words = replace(words, text=f"{words.text} Your message is safe.".strip())
        if case.state is not State.TRYING or not trouble.clears:
            case.state = State.ASKING
        now = time.time()
        waits = trouble.clears and now < self._keep_trying_until
        case.next_try = now + wait_before(self._tries, trouble) if waits else None
        if not waits:
            case.state = State.ASKING
        case.trying = False
        case.tries = self._tries
        if is_news:
            await self._look_for_others(case, self._calls.need(self._pin, trouble))
        await case.show()

    async def _try(self, case: Case, how: Patience) -> None:
        self._tries += 1
        self._attempt = _Attempt(self._calls.make, self._pin, how)
        case.next_try, case.trying, case.tries = None, True, self._tries
        await case.show()

    async def _told(self, case: Case, said: Answer) -> None:
        """The user answered."""
        self._keep_trying_until = time.time() + _KEEP_TRYING_SEC
        if said.do is Do.STOP:
            self._seat.stopped = case.words
            await case.close("stopped")
            raise ModelGaveUp(case.words)
        if said.do is Do.KEEP:
            case.state = State.TRYING
            if case.next_try is None and not case.trying:
                await self._try(case, NONE)
            else:
                await case.show()
            return
        try:
            pin = self._calls.move(self._pin, said.model)
        except Exception:  # noqa: BLE001 — not a model this can run; the prompt stays as it is
            logger.warning("cannot switch to %s", said.model, exc_info=True)
            await case.show()
            return
        if case.trying and pin.target.reference == self._pin.target.reference:
            return  # clicked twice: it is being tried
        if self._attempt is not None:
            await self._attempt.drop()
        self._pin, self._picked, self._tries = pin, said.model, 0
        case.state = State.SWITCHING
        case.model = (pin.target.reference, model_label(pin.target.model))
        await self._try(case, QUICK)

    async def _answers(self, case: Case) -> None:
        """The model is answering, so the prompt can go."""
        if not self._picked:
            await case.close("answered")
            return
        if self._pin.target.reference != self._first:
            self._seat.instead[self._first] = self._picked
        try:
            await self._calls.remember(self._picked)
        except Exception:  # noqa: BLE001 — the answer is worth more than the setting
            logger.warning("could not keep %s for this chat", self._picked, exc_info=True)
        await case.close("switched")

    def _failure(self) -> Trouble:
        """What went wrong with the attempt that just failed."""
        attempt, self._attempt = self._attempt, None
        assert attempt is not None
        exc = attempt.task.exception()
        assert isinstance(exc, Exception)
        return self._read(exc, began=attempt.began.done())

    def _until_next_try(self, case: Case) -> float | None:
        return None if case.next_try is None else max(0.0, case.next_try - time.time())

    # ─── other models ────────────────────────────────────────────────────

    async def _look_for_others(self, case: Case, need: Need) -> None:
        """Start looking, and wait a moment so the prompt appears with one to offer."""
        if self._search is not None:
            self._search.cancel()
        first = asyncio.Event()
        case.suggestions, case.searching = [], True
        self._search = asyncio.create_task(self._find_others(case, need, first))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(first.wait(), _FIRST_SUGGESTION_SEC)

    async def _find_others(self, case: Case, need: Need, first: asyncio.Event) -> None:
        try:
            case.suggestions = await asyncio.to_thread(self._calls.suggester.set_up, need)
            if case.suggestions:
                first.set()
            found = await asyncio.to_thread(self._calls.suggester.available, need)
            known = {each.label for each in case.suggestions}
            # Added below the ones on screen, so no button moves under a click.
            more = [each for each in found if each.label not in known]
            case.suggestions = [*case.suggestions, *more][:_OFFERED]
        except Exception:  # noqa: BLE001 — the prompt can do without them
            logger.warning("could not look for other models", exc_info=True)
        case.searching = False
        first.set()
        if case.state is not State.OVER:
            await case.show()


__all__ = ["Calls", "Pinned", "Rescue"]
