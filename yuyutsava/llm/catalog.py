"""What is known about a model before it is called: its context window and output limit.

The window is what the context budget steers under — when compaction triggers,
what the context meter shows. For one model it is, first to last:

1. the alias's ``context_window`` in ``models.toml`` — the owner's word;
2. the model's own profile, as its SDK publishes it (LangChain's model profiles);
3. the usual window of its family — Claude's whether on Anthropic, Bedrock or
   Vertex, Gemini's, an open model's.

:func:`default_context_window` answers for a provider type alone, for the
environment route that names no model family (``LLM_PROVIDER``).
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from yuyutsava.llm.target import ModelTarget

#: The window to assume for a provider type that is not listed.
FALLBACK_CONTEXT_WINDOW = 128_000

#: Input window per provider type, in tokens.
_CONTEXT_WINDOWS: dict[str, int] = {
    # Gemini takes ~1M, on Vertex and on AI Studio.
    "vertex": 1_000_000,
    "google": 1_000_000,
    # Claude takes 200k, from Anthropic and on Bedrock.
    "anthropic": 200_000,
    "bedrock": 200_000,
    # Local models: a small window unless the server is configured larger.
    "ollama": 8_192,
    # Groq's open models, OpenRouter's common window, the GPT-4o family,
    # Mistral Large, Command R: all 128k.
    "groq": 128_000,
    "openrouter": 128_000,
    "openai": 128_000,
    "openai_compatible": 128_000,
    "azure": 128_000,
    "mistral": 128_000,
    "cohere": 128_000,
}


#: The usual window of each family Vertex serves, where it differs from the type's.
_VERTEX_FAMILY_WINDOWS: dict[str, int] = {
    "gemini": 1_000_000,
    "anthropic": 200_000,
    "maas": 128_000,
}


def default_context_window(provider_type: str) -> int:
    """The input window to steer under for a model of *provider_type*."""
    return _CONTEXT_WINDOWS.get(provider_type, FALLBACK_CONTEXT_WINDOW)


def context_window(target: ModelTarget, profile: Mapping[str, Any] | None = None) -> int:
    """The input window for *target*'s model; *profile* is the built model's ``.profile``."""
    if target.entry is not None and target.entry.context_window:
        return target.entry.context_window
    window = (profile or {}).get("max_input_tokens")
    if isinstance(window, int) and window > 0:
        return window
    if target.type == "vertex":
        return _VERTEX_FAMILY_WINDOWS[target.family]
    return default_context_window(target.type)


#: The most a Claude model LangChain does not list yet can write. Every model newer
#: than its table takes at least this.
_CLAUDE_OUTPUT = 64_000

#: The part of a Claude window left above the point compaction fires at (0.7 by
#: default). Claude counts input plus ``max_tokens`` against the window, so asking
#: for more could refuse a request that fits.
_CLAUDE_ROOM = 0.3

#: A Claude id inside whatever a route wraps it in: ``us.anthropic.…-v1:0`` on
#: Bedrock, ``…@20250929`` on Vertex.
_CLAUDE_ID = re.compile(r"claude-[a-z0-9.-]+?(?=-v\d+(?::\d+)?$|@|$)")


def claude_id(model: str) -> str | None:
    """The bare Claude id in *model*, whichever route spelled it; ``None`` if it is not Claude."""
    found = _CLAUDE_ID.search(model)
    return found.group() if found is not None else None


def _listed_claude_output(model: str) -> int | None:
    """What LangChain's own table says *model* can write, on any route.

    ``ChatAnthropicVertex`` carries no profile and Bedrock's misses dated ids, so
    the table is read directly. Pinned by ``test_output_limit.py``.
    """
    name = claude_id(model)
    if name is None:
        return None
    try:
        profiles = importlib.import_module("langchain_anthropic.data._profiles")._PROFILES
    except ImportError:
        return None
    limit = (profiles.get(name) or {}).get("max_output_tokens")
    return limit if isinstance(limit, int) and limit > 0 else None


def claude_output_limit(model: str, window: int) -> int:
    """The ``max_tokens`` to send for Claude *model*, whose API requires one."""
    return min(_listed_claude_output(model) or _CLAUDE_OUTPUT, int(window * _CLAUDE_ROOM))


__all__ = [
    "FALLBACK_CONTEXT_WINDOW",
    "claude_id",
    "claude_output_limit",
    "context_window",
    "default_context_window",
]
