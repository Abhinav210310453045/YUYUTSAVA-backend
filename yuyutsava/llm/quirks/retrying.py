"""Try a model call again when waiting can fix it — one ladder, for every provider.

The SDKs disagree about this. ``langchain_google_vertexai`` retries only the call
that *opens* a stream, so a 429 arriving on the first read escapes it; OpenAI's and
Anthropic's retry twice within a few seconds; some don't retry at all. Left alone
they also stack: their retries inside these multiply into minutes of silence. So
the providers build their models with the SDK's own retries off, and this mixin
does it once, the same way, for all of them.

**Only before the first chunk.** Until then no word has reached the screen, so a
fresh attempt cannot repeat any. After it the stream is handed through untouched.

**How long to keep trying is the caller's to say** (:class:`Patience`), because only
the caller knows who is waiting. Someone watching a chat is asked what to do after
one quick second try; an agent working in the background waits minutes.

Same shape as the other quirks (``gemini_parts.parts_safe``,
``loop_affinity.loop_pinned``): a mixin plus a cached class factory, with no state
on the model.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Awaitable, Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache

from yuyutsava.config.env import env_float, env_int
from yuyutsava.llm.naming import model_label
from yuyutsava.llm.trouble import Kind, Trouble, read_trouble
from yuyutsava.run_context import thread_id_from_runtime

logger = logging.getLogger("yuyutsava.llm.retry")

# Indirections so tests can patch the sleeps without touching asyncio/time.
_asleep = asyncio.sleep
_sleep = time.sleep
_now = time.monotonic

#: Seconds before each new attempt, when the provider doesn't name its own wait.
LADDER = (2.0, 4.0, 8.0, 16.0, 30.0, 60.0)


def wait_before(attempt: int, trouble: Trouble) -> float:
    """How long to wait before trying again, *attempt* attempts in (from 0)."""
    if trouble.retry_after is not None:
        return max(1.0, trouble.retry_after)
    return LADDER[min(attempt, len(LADDER) - 1)]


# --------------------------------------------------------------------------- #
# Patience                                                                     #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Patience:
    """How many times to try again, and for how long in all."""

    retries: int
    seconds: float
    #: Try again about a second later, whatever the provider asks for.
    soon: bool = False
    #: Awaited when the answer starts, which is long before a long one is finished, and
    #: before any of it is passed on. For calls made with ``await``.
    answering: Callable[[], Awaitable[None]] | None = None


#: Someone is watching and will be asked: one more try, a second later.
QUICK = Patience(1, 3.0, soon=True)
#: Whoever called is doing the waiting.
NONE = Patience(0, 0.0)
#: An agent nobody is watching. Worth waiting out a busy spell for.
LONG = Patience(20, 600.0)

#: A call that belongs to nobody in particular: a summary, a title.
_USUAL = Patience(6, 90.0)

_patience: ContextVar[Patience | None] = ContextVar("yuyutsava_model_patience", default=None)
#: Set while an attempt is under way: some SDKs serve ``_agenerate`` from their own
#: ``_astream``, and both are wrapped.
_trying: ContextVar[bool] = ContextVar("yuyutsava_model_trying", default=False)


@contextlib.contextmanager
def patience(value: Patience) -> Iterator[None]:
    """Give every model call made inside the block *value*'s patience."""
    token = _patience.set(value)
    try:
        yield
    finally:
        _patience.reset(token)


def _current_patience() -> Patience:
    chosen = _patience.get()
    if chosen is not None:
        return chosen
    seconds = env_float("VERTEX_RETRY_BUDGET_SEC", default=_USUAL.seconds)
    return Patience(
        max(0, env_int("VERTEX_MAX_RETRIES", default=_USUAL.retries)),
        seconds if seconds > 0 else _USUAL.seconds,
    )


# --------------------------------------------------------------------------- #
# Telling someone                                                              #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Waiting:
    """One model being waited for."""

    model: str
    #: Which new attempt this is, from 1.
    attempt: int
    #: Seconds until it.
    delay: float
    trouble: Trouble
    #: The conversation or task it holds up; ``""`` outside one.
    thread_id: str = ""

    def why(self) -> str:
        """What is wrong with it."""
        wrong = "is busy" if self.trouble.kind is Kind.BUSY else "isn't answering"
        return f"{model_label(self.model)} {wrong}"

    def line(self) -> str:
        """It in one line, for a status."""
        return f"{self.why()} · trying again in {max(1, round(self.delay))}s"


#: Called before every wait. The terminal shows it as spinner text. Best-effort: a
#: listener that raises is logged and skipped, never propagated into a model call.
WaitListener = Callable[[Waiting], None]
_listeners: list[WaitListener] = []


def add_wait_listener(callback: WaitListener) -> Callable[[], None]:
    """Register *callback*; returns the function that removes it.

    A list rather than one slot, so a second registration cannot silently
    replace the first, and each owner removes only its own.
    """
    _listeners.append(callback)

    def _remove() -> None:
        with contextlib.suppress(ValueError):
            _listeners.remove(callback)

    return _remove


def _tell(waiting: Waiting) -> None:
    for callback in list(_listeners):
        try:
            callback(waiting)
        except Exception:  # noqa: BLE001 — a broken listener must not fail the call
            logger.debug("wait listener raised", exc_info=True)


# --------------------------------------------------------------------------- #
# The mixin                                                                    #
# --------------------------------------------------------------------------- #


def _label(model: object) -> str:
    for name in ("model_name", "model", "model_id"):
        value = getattr(model, name, None)
        if isinstance(value, str) and value:
            return value
    return type(model).__name__


@contextlib.contextmanager
def _attempt() -> Iterator[None]:
    token = _trying.set(True)
    try:
        yield
    finally:
        _trying.reset(token)


class _Ladder:
    """The attempts of one call: whether to make another, and when."""

    def __init__(self, model: object) -> None:
        self._model = _label(model)
        self._patience = _current_patience()
        self._started = _now()
        self._attempt = 0

    async def answering(self) -> None:
        """The provider answered, so nothing after this is tried again."""
        if self._patience.answering is not None:
            await self._patience.answering()

    def next_wait(self, exc: BaseException) -> float | None:
        """Seconds until the next attempt, or ``None`` to give up and raise *exc*.

        Stopping at a time limit is what turns a busy provider into something the
        caller can report, instead of a spinner that never returns.
        """
        trouble = read_trouble(exc)
        if trouble is None or not trouble.clears:
            return None
        delay = self._delay(trouble)
        elapsed = _now() - self._started
        if self._attempt >= self._patience.retries or elapsed + delay > self._patience.seconds:
            if self._attempt:
                logger.warning(
                    "%s: %s — giving up after %d more tries in %.0fs",
                    self._model,
                    trouble.kind,
                    self._attempt,
                    elapsed,
                )
            return None
        self._attempt += 1
        logger.warning(
            "%s: %s — try %d in %.1fs", self._model, trouble.kind, self._attempt + 1, delay
        )
        thread_id = thread_id_from_runtime(default="")
        _tell(Waiting(self._model, self._attempt, delay, trouble, thread_id))
        return delay

    def _delay(self, trouble: Trouble) -> float:
        if self._patience.soon:
            return random.uniform(0.7, 1.3)
        wait = wait_before(self._attempt, trouble)
        # Spread out, so many callers don't come back together; never earlier than asked.
        return wait * random.uniform(0.5, 1.0) if trouble.retry_after is None else wait


class _RetryingMixin:
    """Make each call again while it fails, for a reason waiting can fix, before its first chunk."""

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[no-untyped-def]
        if _trying.get():
            async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
                yield chunk
            return
        ladder = _Ladder(self)
        while True:
            chunks = super()._astream(messages, stop, run_manager, **kwargs)
            try:
                with _attempt():
                    first = await chunks.__anext__()
            except StopAsyncIteration:
                return
            except Exception as exc:  # noqa: BLE001 — the ladder decides, and re-raises by default
                delay = ladder.next_wait(exc)
                if delay is None:
                    raise
                await _asleep(delay)
                continue
            await ladder.answering()
            yield first
            async for chunk in chunks:
                yield chunk
            return

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[no-untyped-def]
        if _trying.get():
            yield from super()._stream(messages, stop, run_manager, **kwargs)
            return
        ladder = _Ladder(self)
        while True:
            chunks = super()._stream(messages, stop, run_manager, **kwargs)
            try:
                with _attempt():
                    first = next(chunks)
            except StopIteration:
                return
            except Exception as exc:  # noqa: BLE001 — the ladder decides, and re-raises by default
                delay = ladder.next_wait(exc)
                if delay is None:
                    raise
                _sleep(delay)
                continue
            yield first
            yield from chunks
            return

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[no-untyped-def]
        if _trying.get():
            return await super()._agenerate(messages, stop, run_manager, **kwargs)
        ladder = _Ladder(self)
        while True:
            try:
                with _attempt():
                    answer = await super()._agenerate(messages, stop, run_manager, **kwargs)
                await ladder.answering()
                return answer
            except Exception as exc:  # noqa: BLE001 — the ladder decides, and re-raises by default
                delay = ladder.next_wait(exc)
                if delay is None:
                    raise
            await _asleep(delay)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[no-untyped-def]
        if _trying.get():
            return super()._generate(messages, stop, run_manager, **kwargs)
        ladder = _Ladder(self)
        while True:
            try:
                with _attempt():
                    return super()._generate(messages, stop, run_manager, **kwargs)
            except Exception as exc:  # noqa: BLE001 — the ladder decides, and re-raises by default
                delay = ladder.next_wait(exc)
                if delay is None:
                    raise
            _sleep(delay)


@lru_cache(maxsize=None)
def retrying(base: type) -> type:
    """*base*, with every call retried as the caller's :class:`Patience` allows.

    Cached for the same reason as the sibling quirks: one stable class object
    per base keeps ``isinstance``, pickling and identity intact.
    """
    return type(f"Retrying{base.__name__}", (_RetryingMixin, base), {})


__all__ = [
    "LADDER",
    "LONG",
    "NONE",
    "QUICK",
    "Patience",
    "WaitListener",
    "Waiting",
    "add_wait_listener",
    "patience",
    "retrying",
    "wait_before",
]
