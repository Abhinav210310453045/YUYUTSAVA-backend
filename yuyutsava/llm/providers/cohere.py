"""Cohere — ``ChatCohere``."""

from __future__ import annotations

from typing import ClassVar

from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr

from yuyutsava.llm.base import BuildOptions, Provider, require
from yuyutsava.llm.discovery import Availability, DiscoveredModel, Discovery
from yuyutsava.llm.providers.listing import get_json
from yuyutsava.llm.quirks.retrying import retrying
from yuyutsava.llm.target import ModelTarget, ProviderAccess

MODELS_URL = "https://api.cohere.com/v1/models"


class CohereProvider(Provider):
    types: ClassVar[tuple[str, ...]] = ("cohere",)
    needs: ClassVar[tuple[str, str] | None] = ("langchain_cohere", "cohere")

    def output_field(self, target: ModelTarget) -> str | None:
        """None: ``ChatCohere`` takes unknown fields and ignores them, ``max_tokens`` included."""
        return None

    def build(self, target: ModelTarget, options: BuildOptions) -> BaseChatModel:
        mod = require("langchain_cohere", provider="Cohere", extra="cohere")
        return retrying(mod.ChatCohere)(
            cohere_api_key=SecretStr(target.secret(target.connection.auth.key)),
            model=target.model,
            **self.settings_for(target, options),
        )

    def discover(self, access: ProviderAccess) -> Discovery:
        """Cohere's ``/v1/models``, restricted to models served on the chat endpoint."""
        key = access.secret(access.connection.auth.key)
        listing = get_json(
            MODELS_URL,
            label="Cohere",
            headers={"Authorization": f"Bearer {key}"},
            params={"endpoint": "chat", "page_size": 1000},
        )
        if listing.problem:
            return Discovery(access.provider, problem=listing.problem, fix=listing.fix)
        return Discovery(access.provider, models=parse_cohere_models(listing.body))


def parse_cohere_models(body: dict) -> tuple[DiscoveredModel, ...]:
    """Cohere's chat models, with window and tool support when listed."""
    return tuple(
        DiscoveredModel(
            id=entry["name"],
            context_window=entry.get("context_length"),
            tools=("tools" in entry["features"]) if entry.get("features") is not None else None,
            availability=Availability.AVAILABLE,
        )
        for entry in body.get("models") or []
    )


__all__ = ["CohereProvider", "parse_cohere_models"]
