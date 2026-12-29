"""Which other model to offer when one fails.

Best first: one that answered lately, then one the user set up and hasn't tried,
then any other their logins can call. The last matters most to someone with a single
model: a provider that serves one usually serves more, and asking it is free.

Never offered: a model that refused this account lately, one whose provider can't be
reached or won't take the login, or one that couldn't hold this conversation.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from yuyutsava.llm.config.messages import location_label, type_label
from yuyutsava.llm.discovery import Availability, DiscoveredModel, Discovery
from yuyutsava.llm.health import Health, ModelHealth
from yuyutsava.llm.naming import model_label, runs_here
from yuyutsava.llm.providers.registry import discover
from yuyutsava.llm.target import ModelTarget, ProviderAccess
from yuyutsava.llm.trouble import Kind, Trouble
from yuyutsava.ports.models import TaskModelSource

logger = logging.getLogger("yuyutsava.llm.suggest")

#: How many are offered. Every other model is a picker away.
_OFFERED = 6
#: How long a provider's list is used before it is asked again.
_LISTED_SEC = 900.0
#: A model busy this recently is offered last.
_LATELY_SEC = 900.0

#: When a whole provider is out of reach, so are its other models.
_PROVIDER_WIDE = frozenset({Kind.OFFLINE, Kind.LOGIN})

#: Listed beside chat models, and not ones to chat with.
_NOT_FOR_CHAT = re.compile(
    r"embed|tts|whisper|speech|audio|transcri|image|imagen|banana|dall|sora|veo|video"
    r"|robotics|moderation|guard|rerank|ocr|omni|live|realtime|search|computer-use",
    re.IGNORECASE,
)
_SMALL = re.compile(r"\b(lite|mini|nano|small|tiny|\d(\.\d)?b)\b", re.IGNORECASE)
_DATED = re.compile(r"[-@](\d{8}|\d{4}-\d{2}-\d{2}|\d{4})(-|$)")


@dataclass(frozen=True)
class Suggestion:
    """One model to offer."""

    #: How ``models.toml`` names it: an alias, or ``<provider>/<model id>``.
    reference: str
    label: str
    #: Why this one: "worked 4 minutes ago".
    note: str

    def wire(self) -> dict[str, str]:
        return {"ref": self.reference, "label": self.label, "note": self.note}


@dataclass(frozen=True)
class Need:
    """What failed, and what a replacement has to be able to do."""

    target: ModelTarget
    trouble: Trouble
    #: Roughly how many tokens the conversation is.
    tokens: int = 0
    #: The input window of the model that failed.
    window: int = 0


class Suggester:
    """Finds models to offer. Reads the network, so it runs on a thread of its own."""

    def __init__(self, models: TaskModelSource, health: ModelHealth) -> None:
        self._models = models
        self._health = health
        self._listed: dict[str, tuple[float, Discovery]] = {}

    def set_up(self, need: Need) -> list[Suggestion]:
        """From the models ``models.toml`` names. No network."""
        found = []
        for reference in self._models.references():
            try:
                found.append((reference, self._models.resolve(reference)))
            except (KeyError, ValueError):
                logger.debug("cannot offer %s", reference, exc_info=True)
        return self._offer(need, found, may_be_busy=True)

    def available(self, need: Need) -> list[Suggestion]:
        """From everything the user's logins can call: a free listing per provider."""
        found = []
        for access in self._models.accesses():
            if need.trouble.kind in _PROVIDER_WIDE and access.provider == need.target.provider:
                continue
            listed = sorted(
                self._list(access).models, key=lambda m: _order(m.id, need.target.model)
            )
            ids = {m.id for m in listed}
            for model in listed:
                if _callable(model) and _DATED.sub("", model.id) not in ids - {model.id}:
                    reference = f"{access.provider}/{model.id}"
                    found.append((reference, self._models.resolve(reference)))
        return self._offer(need, found, may_be_busy=False)

    def _list(self, access: ProviderAccess) -> Discovery:
        at, listed = self._listed.get(access.provider, (0.0, None))
        if listed is not None and time.monotonic() - at < _LISTED_SEC:
            return listed
        try:
            listed = discover(access)
        except Exception as exc:  # noqa: BLE001 — a provider that can't be listed is not offered
            logger.debug("could not list %s", access.provider, exc_info=True)
            return Discovery(access.provider, problem=str(exc))
        if listed.ok:
            self._listed[access.provider] = (time.monotonic(), listed)
        return listed

    def _offer(
        self, need: Need, found: Iterable[tuple[str, ModelTarget]], *, may_be_busy: bool
    ) -> list[Suggestion]:
        seen = {need.target.served_as}
        ranked: list[tuple[tuple[Any, ...], ModelTarget, Suggestion]] = []
        for position, (reference, target) in enumerate(found):
            if target.served_as in seen or self._ruled_out(need, target):
                continue
            seen.add(target.served_as)
            health = self._health.of(target.served_as)
            busy = health.failed > max(health.worked, time.time() - _LATELY_SEC)
            if busy and not may_be_busy:
                continue
            offline = need.trouble.kind is Kind.OFFLINE and not runs_here(target)
            rank = (busy, offline, not health.ok, -health.worked if health.ok else 0.0, position)
            said = Suggestion(reference, _label(target, need), _note(target, health, need))
            ranked.append((rank, target, said))
        offered = []
        for _rank, target, said in sorted(ranked, key=lambda each: each[0]):
            if len(offered) == _OFFERED:
                break
            if self._fits(need, target):
                offered.append(said)
        return offered

    def _ruled_out(self, need: Need, target: ModelTarget) -> bool:
        if need.trouble.kind in _PROVIDER_WIDE and target.provider == need.target.provider:
            return True
        return self._health.of(target.served_as).refused

    def _fits(self, need: Need, target: ModelTarget) -> bool:
        """Whether *target* can hold the conversation, which also takes a login that works."""
        try:
            window = self._models.window(target)
        except Exception:  # noqa: BLE001 — a model that can't be built is not offered
            logger.debug("cannot offer %s", target.reference, exc_info=True)
            return False
        if need.trouble.kind is Kind.TOO_LONG:
            return window > need.window
        return not window or need.tokens < 0.9 * window


def _callable(model: DiscoveredModel) -> bool:
    """Whether this account can chat with *model* now, as far as its provider says."""
    if model.tools is False or _NOT_FOR_CHAT.search(model.id):
        return False
    unsaid = model.availability is Availability.UNKNOWN and not model.note
    return model.availability is Availability.AVAILABLE or unsaid


def _order(model: str, failed: str) -> tuple[Any, ...]:
    """Sorts a provider's list: the failed model's family, full-sized, stable, newest."""
    family = re.split(r"[-_./:]", failed.rsplit("/", 1)[-1])[0]
    version = re.search(r"\d+(\.\d+)?", model)
    return (
        family not in model,
        bool(_SMALL.search(model)),
        "preview" in model or "exp" in model,
        -float(version.group()) if version and len(version.group()) < 5 else 0.0,
        model,
    )


def _label(target: ModelTarget, need: Need) -> str:
    """The model's name; with where it runs, when it is the model that failed."""
    label = model_label(target.model)
    if target.model != need.target.model or not target.location:
        return label
    return f"{label} in {location_label(target.location)}"


def _note(target: ModelTarget, health: Health, need: Need) -> str:
    note = health.in_words() or "not tried yet"
    if runs_here(target):
        return f"{note} · runs on this computer"
    if target.provider != need.target.provider:
        return f"{note} · {type_label(target.type)}"
    return note


__all__ = ["Need", "Suggester", "Suggestion"]
