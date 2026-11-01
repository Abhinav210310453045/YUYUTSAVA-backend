"""Which style each model uses: the map itself.

Written from each provider's own docs on 2026-10-31 and pinned, level by level,
through the real SDKs by ``test/framework_contract/test_thinking_contract.py``. A
model with no row is sent nothing. If a row is wrong the refusal is caught
(``llm/switch.py``), so a mistake here costs a notice, not a chat.
"""

from __future__ import annotations

import re
from typing import Any

from yuyutsava.llm.catalog import claude_id, claude_output_limit
from yuyutsava.llm.thinking.facts import ThinkingFacts
from yuyutsava.llm.thinking.levels import ThinkingLevel, ladder
from yuyutsava.llm.thinking.styles import NO_THINKING, Style

_OFF = ThinkingLevel.OFF
_ALL = ("minimal", "low", "medium", "high")
_LMH = ("low", "medium", "high")


def _by_prefix(table: dict[str, Any], name: str) -> Any:
    """The entry whose prefix matches *name*, longest first; ``None`` when none does."""
    found = max((prefix for prefix in table if name.startswith(prefix)), key=len, default=None)
    return table[found] if found is not None else None


# ─── Gemini ───────────────────────────────────────────────────────────────

#: What each Gemini line offers. Google's own table; a line it does not list takes
#: the three levels every current model shares.
_GEMINI_LEVELS = {
    "gemini-3-pro": ("low", "high"),
    "gemini-3-flash": _ALL,
    "gemini-3.1-pro": _LMH,
    "gemini-3.1-flash-lite": ("minimal", "medium", "high"),
    "gemini-3.5": _ALL,
    "gemini-3.6": _ALL,
    "gemini-3.8": _LMH,
    "gemini-4": _LMH,
}
_GEMINI_FROM_3 = re.compile(r"gemini-[3-9]")

#: 2.5 takes token budgets: Off, Low, Medium, High, Max. Pro cannot stop.
_BUDGETS_25 = (0, 2048, 8192, 24_576, 24_576)
_BUDGETS_25_PRO = (128, 2048, 8192, 24_576, 32_768)


def _send_gemini_level(word: str, level: ThinkingLevel) -> dict[str, Any]:
    return {"thinking_level": word, "include_thoughts": level is not _OFF}


def _send_gemini_budget(word: int, level: ThinkingLevel) -> dict[str, Any]:
    return {"thinking_budget": word, "include_thoughts": level is not _OFF}


def gemini_style(model: str) -> Style:
    """Gemini on Vertex or AI Studio. Vertex ids can carry a resource prefix."""
    name = model.rsplit("/", 1)[-1]
    if name.startswith("gemini-2.5"):
        pro = name.startswith("gemini-2.5-pro")
        words = dict(zip(ThinkingLevel, _BUDGETS_25_PRO if pro else _BUDGETS_25, strict=True))
        return Style("gemini-budget", words, _send_gemini_budget, stops=not pro)
    offered = _by_prefix(_GEMINI_LEVELS, name)
    if offered is None and not _GEMINI_FROM_3.match(name):
        return NO_THINKING
    # ``minimal`` is not off: Google says the model may still reason a little.
    return Style("gemini-level", ladder(offered or _LMH), _send_gemini_level, stops=False)


# ─── Claude: Anthropic, Vertex and Bedrock ────────────────────────────────

_CLAUDE_EFFORTS = ("low", "medium", "high", "max")
#: Before the thinking API.
_CLAUDE_NONE = re.compile(r"claude-(?:instant|[12]|3-(?:[0-6]|opus|sonnet|haiku|5))")
#: Claude 3.7 to 4.5 take a token budget, and Claude 4.6 and later refuse one.
_CLAUDE_BUDGET = re.compile(r"claude-(?:3-7|[a-z]+-4-(?:[0-5](?!\d)|\d{8}))")
#: Claude models that refuse ``disabled``: they think at their lowest instead.
_CLAUDE_ALWAYS_THINKS = ("claude-opus-5-5", "claude-fable", "claude-mythos")
#: Refuses ``disabled``, and takes this instead: no thinking up front, only between tools.
_CLAUDE_BETWEEN_TOOLS = "claude-sonnet-5-5"
#: What Claude's output limit leaves for an answer once it has thought its hardest.
_ANSWER_ROOM = 8192
_CLAUDE_WINDOW = 200_000


def _send_claude_adaptive(word: str, level: ThinkingLevel) -> dict[str, Any]:
    if word in ("disabled", "between_tools"):
        return {"thinking": {"type": word}}
    return {
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": {"effort": word},
    }


def _send_claude_budget(word: int | str, level: ThinkingLevel) -> dict[str, Any]:
    if word == "disabled":
        return {"thinking": {"type": "disabled"}}
    return {"thinking": {"type": "enabled", "budget_tokens": word}}


def claude_style(model: str) -> Style:
    """Claude on any route. It takes no ``temperature`` once it thinks."""
    name = claude_id(model)
    if name is None or _CLAUDE_NONE.match(name):
        return NO_THINKING
    if _CLAUDE_BUDGET.match(name):
        # A budget must stay under max_tokens, and some of these write only 32,000.
        room = claude_output_limit(name, _CLAUDE_WINDOW) - _ANSWER_ROOM
        words = {
            ThinkingLevel.OFF: "disabled",
            ThinkingLevel.LOW: 4096,
            ThinkingLevel.MEDIUM: 10_000,
            ThinkingLevel.HIGH: min(32_000, room),
            ThinkingLevel.MAX: room,
        }
        return Style("claude-budget", words, _send_claude_budget, temperature=False)
    if name.startswith(_CLAUDE_ALWAYS_THINKS):
        words, stops = ladder(_CLAUDE_EFFORTS), False
    elif name.startswith(_CLAUDE_BETWEEN_TOOLS):
        words, stops = ladder(_CLAUDE_EFFORTS, off="between_tools"), False
    else:
        words, stops = ladder(_CLAUDE_EFFORTS, off="disabled"), True
    return Style("claude-adaptive", words, _send_claude_adaptive, stops=stops, temperature=False)


# ─── OpenRouter ───────────────────────────────────────────────────────────

_OPENROUTER_EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")
#: Publishers whose current models refuse a ``temperature`` through OpenRouter too.
_OPENROUTER_NO_TEMPERATURE = ("anthropic/", "openai/")


def _send_openrouter(word: str, level: ThinkingLevel) -> dict[str, Any]:
    if word == "off":
        return {"extra_body": {"reasoning": {"enabled": False}}}
    return {"extra_body": {"reasoning": {"effort": word}}}


def openrouter_style(model: str, facts: ThinkingFacts | None = None) -> Style:
    """OpenRouter's one ``reasoning`` setting, fitted to what it says the model takes."""
    if facts is not None and not facts.supported:
        return NO_THINKING
    offered = (facts.efforts if facts is not None else ()) or _OPENROUTER_EFFORTS
    mandatory = facts is not None and facts.mandatory
    return Style(
        "openrouter",
        ladder(offered, off=None if mandatory else "off"),
        _send_openrouter,
        stops=not mandatory,
        temperature=not model.startswith(_OPENROUTER_NO_TEMPERATURE),
        echo=("reasoning_details",),
    )


# ─── OpenAI and Azure ─────────────────────────────────────────────────────

#: What each line offers, and its word for no thinking, where it has one.
_OPENAI_EFFORTS: dict[str, tuple[tuple[str, ...], str | None]] = {
    "o1": (_LMH, None),
    "o3": (_LMH, None),
    "o4": (_LMH, None),
    "gpt-5": (_ALL, None),
    "gpt-5.1": (_LMH, "none"),
    "gpt-5.2": (_LMH, "none"),
    "gpt-5.3": (_LMH, "none"),
    "gpt-5.4": (_LMH, "none"),
    "gpt-5.5": (("low", "medium", "high", "xhigh"), "none"),
    "gpt-5.6": (("low", "medium", "high", "xhigh"), "none"),
    "gpt-6": (("minimal", "low", "medium", "high", "xhigh", "max"), None),
    "gpt-6.1": (("low", "medium", "high", "xhigh", "max"), None),
}


def _send_responses(word: str, level: ThinkingLevel) -> dict[str, Any]:
    reasoning = {"effort": word} if level is _OFF else {"effort": word, "summary": "auto"}
    return {
        "use_responses_api": True,
        "reasoning": reasoning,
        "include": ["reasoning.encrypted_content"],
        "store": False,
    }


def _send_effort(word: str, level: ThinkingLevel) -> dict[str, Any]:
    return {"reasoning_effort": word}


def _effort_style(name: str, model: str, send: Any, **style: Any) -> Style:
    line = _by_prefix(_OPENAI_EFFORTS, model)
    if line is None:
        return NO_THINKING
    offered, off = line
    return Style(name, ladder(offered, off=off), send, stops=off is not None, **style)


def openai_style(model: str) -> Style:
    """OpenAI. Newer models take tools only on the Responses API, and no ``temperature``."""
    return _effort_style("openai-responses", model, _send_responses, temperature=False)


def azure_style(model: str) -> Style:
    """Azure, on Chat Completions: the default ``api_version`` predates Responses."""
    return _effort_style(
        "azure-effort", model, _send_effort, temperature=False, shows_text=False
    )


# ─── the other hosts ──────────────────────────────────────────────────────

_OLLAMA_EFFORTS = ("low", "medium", "high", "max")
_GROK = "grok-4"
_GROK_EFFORTS = ("low", "medium", "high", "xhigh")
_GROQ_GPT_OSS = "openai/gpt-oss"
_MISTRAL_EFFORTS: dict[str, tuple[tuple[str, ...], str | None]] = {
    "mistral-small-2603": (("high",), "none"),
    "mistral-medium-3-5": (("high",), "none"),
    "mistral-large-4-0": (_LMH, None),
    "zai-glm-5-3": (("low", "high", "max"), None),
}


def ollama_style(facts: ThinkingFacts | None = None) -> Style:
    """Ollama's ``/v1``, which reads ``reasoning_effort`` and maps it to each model's own."""
    if facts is not None and not facts.supported:
        return NO_THINKING
    return Style("ollama", ladder(_OLLAMA_EFFORTS, off="none"), _send_effort)


def groq_style(model: str) -> Style:
    """Groq. GPT-OSS is the only line here with levels to choose from."""
    if not model.startswith(_GROQ_GPT_OSS):
        return NO_THINKING
    return Style("groq-effort", ladder(_LMH), _send_effort, stops=False)


def compatible_style(model: str) -> Style:
    """Any other OpenAI-compatible server. xAI is the one with a verified row."""
    if not model.startswith(_GROK):
        return NO_THINKING
    return Style("xai-effort", ladder(_GROK_EFFORTS), _send_effort, stops=False)


def _send_mistral(word: str, level: ThinkingLevel) -> dict[str, Any]:
    return {"model_kwargs": {"reasoning_effort": word}}


def mistral_style(model: str) -> Style:
    """Mistral, whose SDK has no field for it, so it goes through ``model_kwargs``."""
    line = _by_prefix(_MISTRAL_EFFORTS, model)
    if line is None:
        return NO_THINKING
    offered, off = line
    return Style("mistral-effort", ladder(offered, off=off), _send_mistral, stops=off is not None)


__all__ = [
    "azure_style",
    "claude_style",
    "compatible_style",
    "gemini_style",
    "groq_style",
    "mistral_style",
    "ollama_style",
    "openai_style",
    "openrouter_style",
]
