"""What a provider says about thinking on its own models, where it says.

OpenRouter's ``/models`` lists each model's efforts and whether reasoning can be
turned off, and Ollama's ``/api/tags`` which models think. Asking is a network
call and models are built on the event loop, so what was learned waits here, and
until it lands the table in ``models.py`` answers alone.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class ThinkingFacts:
    """What a provider said about one model."""

    #: Whether it thinks at all.
    supported: bool = True
    #: The efforts it takes, least to most. Empty means the provider did not say.
    efforts: tuple[str, ...] = ()
    #: Whether it always thinks, so reasoning cannot be turned off.
    mandatory: bool = False


_lock = threading.Lock()
_known: dict[tuple[str, str], ThinkingFacts] = {}


def learn_thinking(provider: str, facts: Iterable[tuple[str, ThinkingFacts]]) -> None:
    """Remember what *provider* said, as ``(model id, facts)`` pairs."""
    with _lock:
        _known.update({(provider, model): fact for model, fact in facts})


def known_thinking(provider: str, model: str) -> ThinkingFacts | None:
    """What *provider* said about *model*, if it has said."""
    with _lock:
        return _known.get((provider, model))


__all__ = ["ThinkingFacts", "known_thinking", "learn_thinking"]
