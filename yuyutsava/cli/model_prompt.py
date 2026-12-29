"""The terminal's side of a model that didn't answer: a numbered list, read while it is
being tried again.

The turn carries on behind the prompt (:mod:`yuyutsava.llm.rescue`), so the answer can
arrive while the user is still reading. The line being typed is then taken away and the
reply starts. The app draws the same thing as a card with buttons.

What is on screen has scrolled past and can't be redrawn, so a number keeps the meaning
it was printed with until something else goes wrong and a new list is printed.
"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import sys
import textwrap
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from yuyutsava.ansi import BOLD, CHROME, KEY, OK, RESET, WARN
from yuyutsava.cli.line_reader import read_line_or_leave
from yuyutsava.cli.render import glyphs as gl
from yuyutsava.cli.render.notices import notice_mark
from yuyutsava.cli.render.protocol import ChatRendererProtocol
from yuyutsava.core.streaming import StreamEvent
from yuyutsava.llm.desk import Answer, Do, State, model_desk

#: Reads one line, and can be cancelled while it waits: the prompt, then what to show
#: beside it.
Reader = Callable[[str, Callable[[], str]], Awaitable[str | None]]

_INDENT = " " * 4
_WIDEST = 76


@dataclass(frozen=True)
class _Choice:
    label: str
    #: What picking it says; ``None`` lists the other models.
    answer: Answer | None
    note: str = ""


def waiting_line(case: dict[str, Any]) -> str:
    """What is happening with the model right now, for a status line."""
    label = case["model"]["label"]
    if case["trying"]:
        return f"Trying {label}…"
    if case["next_try"] is None:
        tried = {0: "", 1: "Tried again, with the same result · "}.get(
            case["tries"], f"Tried {case['tries']} more times, with the same result · "
        )
        return f"{tried}Waiting for your choice"
    seconds = max(1, round(case["next_try"] - time.time()))
    again = f" · try {case['tries'] + 1}" if case["tries"] else ""
    return f"Trying {label} again in {seconds}s{again}"


class _Status:
    """The case's status line, counted down each time it is drawn."""

    def __init__(self, case: dict[str, Any]) -> None:
        self._case = case

    def line(self) -> str:
        return waiting_line(self._case)


class ModelPrompt:
    """One turn's prompts. Give it every ``model_trouble`` event."""

    def __init__(
        self,
        thread_id: str,
        *,
        renderer: ChatRendererProtocol | None = None,
        read: Reader = read_line_or_leave,
    ) -> None:
        self._thread_id = thread_id
        self._renderer = renderer
        self._read = read
        self._case: dict[str, Any] = {}
        self._choices: list[_Choice] = []
        #: The trouble the list on screen is about.
        self._told = ("", "")
        #: The user asked for the other models before any had been found.
        self._owed_others = False
        self._reading: asyncio.Task[None] | None = None

    async def on_event(self, event: StreamEvent) -> None:
        """A turn's event: the model's trouble here, anything else to the renderer."""
        if event.kind == "model_trouble":
            await self.show(event.data)
        elif self._renderer is not None:
            await self._renderer.render(event)

    async def show(self, case: dict[str, Any]) -> None:
        self._case = case
        if case["state"] == State.OVER:
            await self.close()
            if case["outcome"] == "switched":
                _say(f"  {OK}{gl.OK}{RESET} Continuing with {case['model']['label']}.")
            return
        if self._renderer is not None:
            self._renderer.note_waiting(_Status(case))
        if case["state"] == State.ASKING:
            self._ask()
        if self._reading is None:
            self._reading = asyncio.create_task(self._read_answers())

    async def close(self) -> None:
        """Take the prompt away, answered or not."""
        reading, self._reading, self._told = self._reading, None, ("", "")
        if reading is not None:
            reading.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reading

    # ─── the list ────────────────────────────────────────────────────────

    def _ask(self) -> None:
        """Print the trouble and the list, once for each trouble."""
        case = self._case
        told = (case["title"], case["text"])
        if told == self._told:
            if self._owed_others and (case["suggestions"] or not case["searching"]):
                self._other_models()
            return
        self._told, self._choices, self._owed_others = told, _choices(case), False
        _say("")
        _say(f"  {WARN}{notice_mark('warning')} {BOLD}{case['title']}{RESET}")
        width = min(_WIDEST, shutil.get_terminal_size().columns - len(_INDENT))
        for line in textwrap.wrap(case["text"], max(20, width)):
            _say(f"{_INDENT}{line}")
        _say("")
        self._list()

    def _list(self) -> None:
        for number, choice in enumerate(self._choices, 1):
            note = f"   {CHROME}{choice.note}{RESET}" if choice.note else ""
            _say(f"{_INDENT}{KEY}{number}{RESET}  {choice.label}{note}")

    # ─── the answer ──────────────────────────────────────────────────────

    async def _read_answers(self) -> None:
        """Read lines until the case is over, which cancels this."""
        with self._renderer.pause() if self._renderer else contextlib.nullcontext():
            while True:
                typed = await self._read("Type a number> ", lambda: waiting_line(self._case))
                if typed is None:  # Ctrl+C, or nothing left to read from
                    self._say_to_the_desk(Answer(Do.STOP))
                    return
                if typed.strip():
                    self._typed(typed.strip())

    def _typed(self, typed: str) -> None:
        if not typed.isdigit() or not 1 <= int(typed) <= len(self._choices):
            _say(f"{_INDENT}{CHROME}Type a number from 1 to {len(self._choices)}.{RESET}")
            return
        choice = self._choices[int(typed) - 1]
        if choice.answer is None:
            self._other_models()
            return
        if choice.answer.do is Do.KEEP:
            _say(f"{_INDENT}{CHROME}{waiting_line(self._case)}. You can still choose.{RESET}")
        elif choice.answer.do is Do.USE:
            _say(f"{_INDENT}{CHROME}Asking {choice.label.removeprefix('Continue with ')}…{RESET}")
        self._say_to_the_desk(choice.answer)

    def _other_models(self) -> None:
        """Every model there is to offer, numbered, with what else can be done at the end."""
        self._owed_others = not self._case["suggestions"] and self._case["searching"]
        if self._owed_others:
            _say(f"{_INDENT}{CHROME}Looking for other models…{RESET}")
            return
        if not self._case["suggestions"]:
            _say(f"{_INDENT}{CHROME}No other model found.{RESET}")
            return
        self._choices = [
            *(_use(each) for each in self._case["suggestions"]),
            _keep(self._case),
            _STOP,
        ]
        _say("")
        self._list()

    def _say_to_the_desk(self, answer: Answer) -> None:
        model_desk().answer(self._thread_id, self._case["case"], answer)


_STOP = _Choice("Stop", Answer(Do.STOP))


def _use(suggestion: dict[str, str], label: str = "{}") -> _Choice:
    answer = Answer(Do.USE, suggestion["ref"])
    return _Choice(label.format(suggestion["label"]), answer, suggestion["note"])


def _keep(case: dict[str, Any]) -> _Choice:
    return _Choice("Keep trying" if case["can_wait"] else "Try again", Answer(Do.KEEP))


def _choices(case: dict[str, Any]) -> list[_Choice]:
    """What the user can do, best first. Waiting comes after another model when it can't help."""
    suggestions = case["suggestions"]
    best = [_use(suggestions[0], "Continue with {}")] if suggestions else []
    more = len(suggestions) > 1 or case["searching"]
    others = [_Choice("Other models", None)] if more else []
    keep = [_keep(case)]
    return [*best, *(keep + others if case["can_wait"] else others + keep), _STOP]


def _say(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


__all__ = ["ModelPrompt", "waiting_line"]
