"""Which files a model can be sent besides text, and how much of them.

There are four kinds: ``image``, ``audio``, ``video`` and ``pdf``. For one model the
answer is, first to last:

1. the alias's ``accepts`` in ``models.toml`` — the owner's word;
2. what the provider's own model list said (OpenRouter and Ollama say it);
3. the model's profile, as its SDK publishes it (LangChain's model profiles);
4. its family: Gemini takes all four, Claude pictures and PDFs, GPT-4o and later the same.

A model nobody knows anything about takes text only: a file it cannot read fails the
whole request, and saying so up front is kinder. Whatever the answer, a kind the route's
SDK cannot put into a request is left out (:data:`_ROUTE_SENDS`).
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from yuyutsava.llm.catalog import claude_id

if TYPE_CHECKING:
    from yuyutsava.llm.target import ModelTarget

IMAGE, AUDIO, VIDEO, PDF = "image", "audio", "video", "pdf"
#: Every kind, in the order they are named to a person.
KINDS: tuple[str, ...] = (IMAGE, PDF, AUDIO, VIDEO)

_EVERYTHING = frozenset(KINDS)
_LOOKS_AND_READS = frozenset({IMAGE, PDF})
_NOTHING: frozenset[str] = frozenset()

#: What each provider type's SDK can put into a request. Checked against the real
#: request builders by ``test/llm/test_attached_files.py``.
_ROUTE_SENDS: dict[str, frozenset[str]] = {
    "vertex": _EVERYTHING,
    "google": _EVERYTHING,
    "anthropic": _LOOKS_AND_READS,
    "bedrock": frozenset({IMAGE, PDF, VIDEO}),
    "openai": frozenset({IMAGE, PDF, AUDIO}),
    "azure": frozenset({IMAGE, PDF, AUDIO}),
    "openrouter": frozenset({IMAGE, PDF, AUDIO}),
    "openai_compatible": frozenset({IMAGE, PDF, AUDIO}),
    "mistral": frozenset({IMAGE}),
    "groq": frozenset({IMAGE}),
    "ollama": frozenset({IMAGE}),
}

#: The profile field that says a model takes each kind.
_PROFILE_FIELDS = {
    IMAGE: "image_inputs",
    PDF: "pdf_inputs",
    AUDIO: "audio_inputs",
    VIDEO: "video_inputs",
}

#: OpenAI's chat models that see: 4o, 4.1, 5 and later. Azure names its deployments
#: freely, so there the alias's ``base_model`` is what is read.
_GPT_THAT_SEES = re.compile(r"^(?:openai/)?gpt-(?:4o|4\.1|[5-9])(?!.*(?:audio|realtime|tts))")

_MB = 1_000_000


@dataclass(frozen=True)
class MediaLimits:
    """The most files one request to a model may carry."""

    #: Bytes of all files together, before base64 makes them a third larger.
    total_bytes: int
    #: Pictures, whatever their size.
    images: int = 20


#: Under what each provider allows for a whole request. Vertex: 40 MB went through
#: (measured 2026-12-30; Google documents 256 MB for video). AI Studio documents
#: 20 MB per request, Anthropic 32 MB; both are for the encoded request.
_LIMITS = {
    "vertex": MediaLimits(40 * _MB),
    "google": MediaLimits(14 * _MB),
    "anthropic": MediaLimits(20 * _MB),
}
_CAUTIOUS = MediaLimits(14 * _MB)


def limits(target: ModelTarget) -> MediaLimits:
    """The most files one request to *target* may carry."""
    if target.type == "vertex" and target.family != "gemini":
        return _CAUTIOUS
    return _LIMITS.get(target.type, _CAUTIOUS)


def accepts(target: ModelTarget, profile: Mapping[str, Any] | None = None) -> frozenset[str]:
    """The kinds of file *target* can be sent; *profile* is the built model's ``.profile``."""
    route = _LOOKS_AND_READS if _is_claude(target) else _ROUTE_SENDS.get(target.type, _NOTHING)
    if target.entry is not None and target.entry.accepts is not None:
        return frozenset(target.entry.accepts) & route
    learned = known_media(target.provider, target.model)
    if learned is not None:
        return learned & route
    published = _published(profile)
    return (published if published is not None else _family_accepts(target)) & route


def _published(profile: Mapping[str, Any] | None) -> frozenset[str] | None:
    """What a profile says; ``None`` when it says nothing about any kind."""
    if not profile or not any(field in profile for field in _PROFILE_FIELDS.values()):
        return None
    return frozenset(kind for kind, field in _PROFILE_FIELDS.items() if profile.get(field))


def _is_claude(target: ModelTarget) -> bool:
    return claude_id(_base_model(target)) is not None


def _base_model(target: ModelTarget) -> str:
    entry = target.entry
    return (entry.base_model if entry is not None else None) or target.model


def _family_accepts(target: ModelTarget) -> frozenset[str]:
    if _is_claude(target):
        return _LOOKS_AND_READS
    if target.family in ("gemini", "google"):
        return _EVERYTHING
    if _GPT_THAT_SEES.match(_base_model(target)):
        return _LOOKS_AND_READS
    return _NOTHING


_lock = threading.Lock()
_known: dict[tuple[str, str], frozenset[str]] = {}


def learn_media(provider: str, facts: Iterable[tuple[str, frozenset[str]]]) -> None:
    """Remember what *provider*'s model list said, as ``(model id, kinds)`` pairs."""
    with _lock:
        _known.update({(provider, model): kinds for model, kinds in facts})


def known_media(provider: str, model: str) -> frozenset[str] | None:
    """What *provider* said *model* takes, if it has said."""
    with _lock:
        return _known.get((provider, model))


__all__ = [
    "AUDIO",
    "IMAGE",
    "KINDS",
    "PDF",
    "VIDEO",
    "MediaLimits",
    "accepts",
    "known_media",
    "learn_media",
    "limits",
]
