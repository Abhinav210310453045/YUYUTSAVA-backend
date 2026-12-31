"""Small text helpers shared across the codebase.

Provider- and domain-agnostic on purpose, and importing only the standard
library, so every layer may use them. The message helpers
(:func:`sanitize_message_metadata`, :func:`flatten_content`) read LangChain
message content by duck typing rather than importing LangChain.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

# What a terminal obeys rather than prints (control codes, in both their 7-bit and
# 8-bit form) and what no screen shows at all (zero-width and text-direction
# marks). Tab and newline are not here.
_HIDDEN = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]"
)


def without_controls(text: str) -> str:
    """*text* with everything a screen would obey or hide taken out."""
    return _HIDDEN.sub("", text)


def visible(text: str) -> str:
    """*text* with everything hidden spelled out: a cursor-up code reads ``\\x1b[A``.

    For what a person is about to approve. Taking the characters out would show
    a command that is not the one that runs.
    """
    return _HIDDEN.sub(lambda m: m.group().encode("unicode_escape").decode("ascii"), text)

# Scalar ``response_metadata`` keys that providers send once per *logical*
# response but that some OpenAI-compatible backends (e.g. OpenRouter) echo in
# every streamed chunk. LangChain's chunk merge concatenates equal string
# values, so these accrete ("stop" -> "stopstop" -> ...). Tunable: callers may
# pass their own ``keys`` set.
DEFAULT_METADATA_SCALAR_KEYS: frozenset[str] = frozenset(
    {
        "finish_reason",
        "model_name",
        "system_fingerprint",
        "service_tier",
        "id",
        "model_provider",
    }
)


def collapse_periodic_repeat(s: str) -> str:
    """Collapse a string that is an exact N-fold repetition of a smaller unit.

    ``"stopstop" -> "stop"``, ``"abcabcabc" -> "abc"``, and an already-clean
    value like ``"default"`` is returned unchanged. Only exact integer
    repetitions collapse — a string that merely *starts* with a repeat is left
    alone. Uses the KMP failure function so it is O(n) and handles 3+ folds.
    """
    n = len(s)
    if n < 2:
        return s
    # Longest-proper-prefix-which-is-also-suffix (KMP) table.
    lps = [0] * n
    k = 0
    for i in range(1, n):
        while k and s[i] != s[k]:
            k = lps[k - 1]
        if s[i] == s[k]:
            k += 1
        lps[i] = k
    period = n - lps[-1]
    if period < n and n % period == 0:
        return s[:period]
    return s


def sanitize_message_metadata(
    message: Any,
    *,
    keys: Iterable[str] = DEFAULT_METADATA_SCALAR_KEYS,
) -> Any:
    """De-accrete repeated scalar strings in a message's ``response_metadata``.

    Mutates *message* in place (the same object LangChain hands us) and returns
    it for convenience. Non-string values, keys outside *keys*, and values that
    are not exact repetitions are left untouched, so clean messages pass through
    byte-for-byte. Safe to call on any object — a missing/!dict
    ``response_metadata`` is a no-op.
    """
    keyset = frozenset(keys)
    meta = getattr(message, "response_metadata", None)
    if isinstance(meta, dict):
        for key in keyset:
            val = meta.get(key)
            if isinstance(val, str) and val:
                collapsed = collapse_periodic_repeat(val)
                if collapsed != val:
                    meta[key] = collapsed
    return message


def flatten_content(content: object) -> str:
    """Flatten LangChain message content (str or block list) to text.

    List content may mix plain-string blocks with {"type":"text"} dicts —
    merge_content appends str chunks to a list-content message as raw strings,
    so both shapes carry prose and must be kept. Dropping the str blocks is
    what truncated the ``final`` event to the first chunk of a reply.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return ""


#: Where the OpenAI-compatible quirk keeps a host's reasoning fields as they arrived
#: (``llm/quirks/openai_reasoning``).
HOST_REASONING = "host_reasoning"


def _thought_of_block(block: dict[str, Any]) -> str:
    """The readable thinking in one content block, in any provider's shape."""
    kind = block.get("type")
    if kind == "thinking":  # Gemini and Claude a string, Mistral a list of text chunks
        return flatten_content(block.get("thinking"))
    if kind == "reasoning_content":  # Bedrock
        return str((block.get("reasoning_content") or {}).get("text") or "")
    if kind == "reasoning":  # OpenAI's Responses API and Cohere summarise
        return str(block.get("reasoning") or "") or "".join(
            str(part.get("text") or "") for part in block.get("summary") or []
        )
    return ""


def _thought_of_host(delta: dict[str, Any]) -> str:
    """The readable thinking in one reasoning delta from an OpenAI-compatible host.

    Hosts send the plain text, the structured details, or both at once, and only
    one may be read or the text doubles.
    """
    plain = delta.get("reasoning") or delta.get("reasoning_content") or delta.get("thinking")
    if isinstance(plain, str):
        return plain
    return "".join(
        str(item.get("text") or item.get("summary") or "")
        for item in delta.get("reasoning_details") or []
    )


def thinking_text(content: object, additional_kwargs: dict[str, Any] | None = None) -> str:
    """A model's thinking from a message or chunk, whichever provider wrote it.

    The one reader, beside :func:`flatten_content`, which never returns any of
    this. Signatures and encrypted reasoning have no text, so they read as nothing.
    """
    parts = [
        _thought_of_block(block)
        for block in (content if isinstance(content, list) else ())
        if isinstance(block, dict)
    ]
    parts += [
        _thought_of_host(delta) for delta in (additional_kwargs or {}).get(HOST_REASONING, ())
    ]
    return "".join(parts)


#: Characters per token, for thinking a provider reports no count for.
_CHARS_PER_TOKEN = 4


def thinking_count(message: Any) -> tuple[int, bool]:
    """How many tokens *message* thought for, and whether the provider said so.

    Gemini and OpenAI-style hosts report it. Claude's SDK does not yet, so its count
    is an estimate from the text, which is a summary and so a low one. An estimate
    never passes the reply's real total, when there is one.
    """
    usage = getattr(message, "usage_metadata", None) or {}
    details = usage.get("output_token_details") if isinstance(usage, dict) else None
    reported = (details or {}).get("reasoning")
    if reported:
        return int(reported), True
    text = thinking_text(
        getattr(message, "content", None), getattr(message, "additional_kwargs", None)
    )
    if not text:
        return 0, True
    estimate = max(1, len(text) // _CHARS_PER_TOKEN)
    total = usage.get("output_tokens") if isinstance(usage, dict) else None
    return (min(estimate, total) if total else estimate), False


#: The ``additional_kwargs`` key on every message the repair or the empty-turn
#: retry writes: ``{"yuyutsava": {"internal": <why>}}``.
INTERNAL_MARK = "yuyutsava"


def internal_kwargs(why: str) -> dict[str, dict[str, str]]:
    """``additional_kwargs`` marking a message as a note to the model, not a reply."""
    return {INTERNAL_MARK: {"internal": why}}


def is_internal(additional_kwargs: Any) -> bool:
    """Whether a message with these ``additional_kwargs`` is an internal note.

    Takes the kwargs rather than a message so the history views can ask it of a
    serialised transcript row as easily as of a live message.
    """
    mark = additional_kwargs.get(INTERNAL_MARK) if isinstance(additional_kwargs, dict) else None
    return isinstance(mark, dict) and bool(mark.get("internal"))


def humanize_duration(seconds: float) -> str:
    """A span of time as a short label: ``42s``, ``3m05s``, ``2h07m``.

    For *how long* something has run — a background task's elapsed time. Past
    an hour the seconds are dropped, because at that scale they are noise.

    Two neighbours deliberately do not use it. The sessions table answers
    *when* ("2h ago", with days), where a single coarse unit reads better in a
    column; ``daemon status`` prints a fixed ``HhMMmSSs`` readout. Different
    questions, so different shapes — this is the one for elapsed time.
    """
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{int(seconds // 60)}m{int(seconds % 60):02d}s"
    return f"{int(seconds // 3600)}h{int((seconds % 3600) // 60):02d}m"
