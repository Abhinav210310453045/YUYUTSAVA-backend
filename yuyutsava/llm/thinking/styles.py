"""What a level becomes in one SDK's constructor. Pure data: no SDK is imported.

A :class:`Style` is one way of asking for thinking. It says what each level is
called on one model and how that is sent, and that is all a provider needs. Claude
is sent the same on all three of its routes; a provider that has to wrap the
settings in a field of its SDK's says so when it builds.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from yuyutsava.llm.thinking.levels import ThinkingLevel

#: One level, as an SDK takes it: the word for it on this model, and the level.
Sender = Callable[[Any, ThinkingLevel], dict[str, Any]]


def _nothing(word: Any, level: ThinkingLevel) -> dict[str, Any]:
    return {}


@dataclass(frozen=True)
class Style:
    """How one model is asked to think."""

    #: Which row of the map this is, for tests and logs.
    name: str
    #: What each level is called on this model. Empty when nothing is sent.
    words: Mapping[ThinkingLevel, Any] = field(default_factory=dict)
    send: Sender = _nothing
    #: Whether Off really stops it. If not, Off is its lowest, and people are told.
    stops: bool = True
    #: Whether it takes a ``temperature``. Several models refuse one outright, at
    #: every level, so this belongs to the model and not to a level.
    temperature: bool = True
    #: Reasoning fields a host sends that must go back with the model's next call.
    echo: tuple[str, ...] = ()
    #: Whether its thinking can be read, not only counted.
    shows_text: bool = True

    @property
    def thinks(self) -> bool:
        """Whether anything is sent to this model about thinking."""
        return bool(self.words)

    def request(self, level: ThinkingLevel) -> dict[str, Any]:
        """The SDK constructor kwargs for *level*."""
        return self.send(self.words[level], level) if self.words else {}

    def plain(self) -> Style:
        """This style sending nothing about thinking. What it knows of the model stays."""
        return replace(self, words={})

    def applied(self, level: ThinkingLevel) -> str:
        """What *level* means on this model, in the provider's own word."""
        return str(self.words.get(level, ""))


#: A model nothing is known about: nothing is sent, and whatever it returns is shown.
NO_THINKING = Style("none")

__all__ = ["NO_THINKING", "Sender", "Style"]
