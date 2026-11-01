"""What a provider says about thinking on its own models, where it says.

OpenRouter's ``/models`` lists each model's efforts and whether reasoning can be
turned off, and Ollama's ``/api/tags`` which models think. Asking is a network
call and models are built on the event loop, so what was learned waits here, and
until it lands the table in ``models.py`` answers alone.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class ThinkingFacts:
    """What a provider said about one model."""

    #: Whether it thinks at all.
    supported: bool = True
    #: The efforts it takes, least to most. Empty means the provider did not say.
    efforts: tuple[str, ...] = ()
    #: Whether it always thinks, so reasoning cannot be turned off.
    mandatory: bool = False
    #: Whether it refused what the map sent, so it is sent nothing more.
    refused: bool = False


_lock = threading.Lock()
_known: dict[tuple[str, str], ThinkingFacts] = {}


def learn_thinking(provider: str, facts: Iterable[tuple[str, ThinkingFacts]]) -> None:
    """Remember what *provider* said, as ``(model id, facts)`` pairs."""
    with _lock:
        _known.update({(provider, model): fact for model, fact in facts})


def refused_thinking(provider: str, model: str) -> None:
    """Remember that *provider* refused what the map sends *model*."""
    with _lock:
        known = _known.get((provider, model)) or ThinkingFacts()
        _known[(provider, model)] = replace(known, refused=True)


def known_thinking(provider: str, model: str) -> ThinkingFacts | None:
    """What *provider* said about *model*, if it has said."""
    with _lock:
        return _known.get((provider, model))


__all__ = ["ThinkingFacts", "known_thinking", "learn_thinking", "refused_thinking"]
