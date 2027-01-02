"""How the setup wizard asks: a list to choose from, a line to type, a secret, yes or no.

The wizard's flow (:mod:`.flow`, :mod:`.full`) talks only to :class:`Prompter`, so
its every branch can be driven by a script of answers; :class:`TerminalPrompter` is
the one people see, in the chat's colours.

An answered list takes itself off the screen and leaves one line saying what was
chosen. A list left standing shows a mark where the cursor began, and reads as the
answer when it is not.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from prompt_toolkit import prompt
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.key_processor import KeyPressEvent

from yuyutsava.ansi import CHROME, DIM, KEY, OK, RESET, WARN
from yuyutsava.cli.picker import BACK, Row, pick


class GoBack(Exception):  # noqa: N818 — an answer, not an error
    """Esc: ask the question before this one again."""


@dataclass(frozen=True)
class Option:
    """One answer to pick: what it returns, how it reads, and a quieter hint beside it."""

    value: Any
    label: str
    hint: str = ""
    #: Shown under the list while this one is selected: the whole story.
    about: str = ""


class Prompter(Protocol):
    """The questions the wizard asks.

    *name* is what the answer is called on the line it leaves behind (``Model``).
    With *back*, Esc raises :class:`GoBack`; without it, Esc does nothing.
    """

    def say(self, text: str = "", *, tone: str = "") -> None:
        """Show a line; *tone* is ``""``, ``"ok"``, ``"warn"``, ``"dim"`` or ``"title"``."""
        ...

    def choose(
        self,
        question: str,
        options: Sequence[Option],
        *,
        default: Any = None,
        name: str = "",
        back: bool = False,
    ) -> Any:
        """One option's value."""
        ...

    def ask(self, question: str, *, default: str = "", back: bool = False) -> str:
        """A line of text; *default* when the answer is empty."""
        ...

    def secret(self, question: str, *, back: bool = False) -> str:
        """A line of text that is never shown or kept in history."""
        ...

    def confirm(self, question: str, *, default: bool = True) -> bool:
        """Yes or no."""
        ...


_TONES = {"ok": OK, "warn": WARN, "dim": DIM, "title": KEY, "": ""}


class TerminalPrompter:
    """:class:`Prompter` at a terminal: arrow-key pickers, typed answers, hidden secrets."""

    def say(self, text: str = "", *, tone: str = "") -> None:
        colour = _TONES.get(tone, "")
        print(f"{colour}{text}{RESET}" if colour else text, file=sys.stderr)

    def choose(
        self,
        question: str,
        options: Sequence[Option],
        *,
        default: Any = None,
        name: str = "",
        back: bool = False,
    ) -> Any:
        rows = [Row(o.value, o.label, now=o.hint, about=o.about) for o in options]
        while (chosen := pick(question, rows, selected=default)) is BACK:
            if back:
                raise GoBack
        label = next(o.label for o in options if o.value == chosen)
        # No ✓: that is for what was checked and works.
        asked = f"{name}:" if name else question
        print(f"  {CHROME}{asked}{RESET} {label}", file=sys.stderr)
        return chosen

    def ask(self, question: str, *, default: str = "", back: bool = False) -> str:
        shown = f" {DIM}[{default}]{RESET}" if default else ""
        answer = prompt(
            ANSI(f"{KEY}{question}{RESET}{shown} {CHROME}❯{RESET} "), key_bindings=_keys(back)
        )
        return answer.strip() or default

    def secret(self, question: str, *, back: bool = False) -> str:
        return prompt(
            ANSI(f"{KEY}{question}{RESET} {DIM}(hidden as you type){RESET} {CHROME}❯{RESET} "),
            is_password=True,
            key_bindings=_keys(back),
        ).strip()

    def confirm(self, question: str, *, default: bool = True) -> bool:
        return self.choose(question, [Option(True, "Yes"), Option(False, "No")], default=default)


def _keys(back: bool) -> KeyBindings | None:
    """Esc for a typed answer: it goes back where there is a question to go back to."""
    if not back:
        return None
    keys = KeyBindings()

    @keys.add("escape", eager=True)
    def _(event: KeyPressEvent) -> None:
        event.app.exit(exception=GoBack())

    return keys


__all__ = ["GoBack", "Option", "Prompter", "TerminalPrompter"]
