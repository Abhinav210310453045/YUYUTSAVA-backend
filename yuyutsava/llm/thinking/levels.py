"""The five levels a person chooses from, and what happens when a model lacks one.

The list is fixed, so it reads the same on every model. A level a model does not
have goes to the nearest it does, and Max is always that model's highest.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum


class ThinkingLevel(str, Enum):
    """How hard a model should think before it answers."""

    OFF = "off"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    MAX = "max"


#: Every level, in the order people are shown them.
LEVELS: tuple[ThinkingLevel, ...] = tuple(ThinkingLevel)

#: What a chat thinks at unless someone says otherwise.
DEFAULT_LEVEL = ThinkingLevel.MEDIUM

#: Providers' words for how hard to think, least to most. Budgets and booleans
#: have no place here: they are written out per model in ``models.py``.
_RANK = {"none": 0, "minimal": 1, "low": 2, "medium": 3, "high": 4, "xhigh": 5, "max": 6}

#: Thinking tokens a ``thinking.budget`` in ``models.toml`` is read as, at most.
_BUDGET_BANDS = (
    (0, ThinkingLevel.OFF),
    (4096, ThinkingLevel.LOW),
    (16_384, ThinkingLevel.MEDIUM),
    (32_768, ThinkingLevel.HIGH),
)


def level_named(name: object) -> ThinkingLevel | None:
    """The level called *name*, or ``None`` when no level is."""
    try:
        return ThinkingLevel(name)
    except ValueError:
        return None


def level_of_budget(tokens: int) -> ThinkingLevel:
    """The level nearest a token budget, the older way of setting thinking."""
    for ceiling, level in _BUDGET_BANDS:
        if tokens <= ceiling:
            return level
    return ThinkingLevel.MAX


def _nearest(word: str, offered: Sequence[str]) -> str:
    """The word in *offered* closest to *word*; on a tie, the higher one."""
    return min(reversed(offered), key=lambda each: abs(_RANK[each] - _RANK[word]))


def ladder(offered: Sequence[str], *, off: str | None = None) -> dict[ThinkingLevel, str]:
    """What each level is called on a model that offers *offered*, least to most.

    *off* is the word that stops it thinking, for a model that has one. A model
    with none thinks at its lowest instead. Max is always its highest.
    """
    return {
        ThinkingLevel.OFF: off if off is not None else offered[0],
        ThinkingLevel.LOW: _nearest("low", offered),
        ThinkingLevel.MEDIUM: _nearest("medium", offered),
        ThinkingLevel.HIGH: _nearest("high", offered),
        ThinkingLevel.MAX: offered[-1],
    }


__all__ = [
    "DEFAULT_LEVEL",
    "LEVELS",
    "ThinkingLevel",
    "ladder",
    "level_named",
    "level_of_budget",
]
