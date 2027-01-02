"""A person at the setup wizard: answers from a list, and writes down all they saw."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from yuyutsava.cli.setup_wizard.prompter import GoBack, Option

#: An answer that is the Esc key.
ESC = object()


class Script:
    """A :class:`~yuyutsava.cli.setup_wizard.prompter.Prompter` that answers in order.

    An answer is a value, an option's label, :data:`ESC`, or a function of the
    options. Running out of answers fails the test, as does one no option has: a
    question nobody expected is the mistake these tests are for.
    """

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.questions: list[str] = []
        self.said: list[str] = []
        #: Everything on screen, in order, options and hints included.
        self.lines: list[str] = []

    @property
    def screen(self) -> str:
        return "\n".join(self.lines)

    def _next(self, question: str, options: Sequence[Option] = (), *, back: bool = False) -> Any:
        self.questions.append(question)
        self.lines.append(f"? {question}")
        for option in options:
            hint = f"   {option.hint}" if option.hint else ""
            self.lines.append(f"    {option.label}{hint}")
            if option.about:
                self.lines.append(f"        {option.about}")
        if not self.answers:
            raise AssertionError(f"no answer scripted for: {question}")
        answer = self.answers.pop(0)
        if answer is ESC:
            if not back:
                raise AssertionError(f"Esc does nothing at: {question}")
            raise GoBack
        return answer

    def say(self, text: str = "", *, tone: str = "") -> None:
        self.said.append(text)
        self.lines.append(text)

    def choose(
        self,
        question: str,
        options: Sequence[Option],
        *,
        default: Any = None,
        name: str = "",
        back: bool = False,
    ) -> Any:
        answer = self._next(question, options, back=back)
        if isinstance(answer, Callable):
            answer = answer(options)
        chosen = next((o for o in options if answer in (o.value, o.label)), None)
        if chosen is None:
            raise AssertionError(f"{answer!r} is not one of {[o.label for o in options]}")
        self.lines.append(f"✓ {name or question} {chosen.label}")
        return chosen.value

    def ask(self, question: str, *, default: str = "", back: bool = False) -> str:
        return self._next(f"{question} [{default}]" if default else question, back=back) or default

    def secret(self, question: str, *, back: bool = False) -> str:
        return self._next(f"{question} (hidden as you type)", back=back)

    def confirm(self, question: str, *, default: bool = True) -> bool:
        answer = self._next(f"{question} [{'yes' if default else 'no'}]")
        if not isinstance(answer, bool):
            raise AssertionError(f"{question!r} wants yes or no, the script says {answer!r}")
        return answer
