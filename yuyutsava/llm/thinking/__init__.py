"""Thinking, for every provider, through one set of levels.

A person picks a level: Off, Low, Medium, High or Max. Every provider spells that
differently, so this package holds the map, and it holds nothing else:

* :mod:`~.levels` — the five levels, and the rule for a level a model lacks;
* :mod:`~.styles` — what a level becomes in one SDK's constructor;
* :mod:`~.models` — which style each model uses;
* :mod:`~.facts` — what a provider says about its own models, where it says.

Providers ask here and pass the answer to their SDK. Nothing above the providers
knows how any of them spells thinking, so moving a conversation from one to
another takes the same path. The other half, reading thinking back, is one
function: :func:`yuyutsava.text.thinking_text`.

Reading is universal and sending is verified. A model with no row gets nothing
sent, so it cannot refuse a request because of us, and whatever it returns is
still shown.
"""

from yuyutsava.llm.thinking.facts import (
    ThinkingFacts,
    known_thinking,
    learn_thinking,
    refused_thinking,
)
from yuyutsava.llm.thinking.levels import (
    DEFAULT_LEVEL,
    LEVELS,
    ThinkingLevel,
    ladder,
    level_named,
    level_of_budget,
)
from yuyutsava.llm.thinking.models import (
    azure_style,
    claude_style,
    compatible_style,
    gemini_style,
    groq_style,
    mistral_style,
    ollama_style,
    openai_style,
    openrouter_style,
)
from yuyutsava.llm.thinking.styles import NO_THINKING, Style

__all__ = [
    "DEFAULT_LEVEL",
    "LEVELS",
    "NO_THINKING",
    "Style",
    "ThinkingFacts",
    "ThinkingLevel",
    "azure_style",
    "claude_style",
    "compatible_style",
    "gemini_style",
    "groq_style",
    "known_thinking",
    "ladder",
    "learn_thinking",
    "level_named",
    "level_of_budget",
    "mistral_style",
    "ollama_style",
    "openai_style",
    "openrouter_style",
    "refused_thinking",
]
