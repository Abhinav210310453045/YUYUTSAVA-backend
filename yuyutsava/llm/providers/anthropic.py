"""Anthropic Claude — ``ChatAnthropic``.

Prompt caching rides on ``AnthropicPromptCachingMiddleware`` in the agent stack,
not here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr

from yuyutsava.llm.base import BuildOptions, Provider, require
from yuyutsava.llm.catalog import claude_output_limit, context_window
from yuyutsava.llm.discovery import Availability, DiscoveredModel, Discovery
from yuyutsava.llm.providers.listing import get_json
from yuyutsava.llm.quirks.retrying import retrying
from yuyutsava.llm.target import ModelTarget, ProviderAccess
from yuyutsava.llm.thinking import Style, claude_style

MODELS_URL = "https://api.anthropic.com/v1/models"


class AnthropicProvider(Provider):
    types: ClassVar[tuple[str, ...]] = ("anthropic",)

    def build(self, target: ModelTarget, options: BuildOptions) -> BaseChatModel:
        # Not behind a yuyutsava extra — the install hint names the dist directly.
        mod = require("langchain_anthropic", provider="Anthropic", install="langchain-anthropic")
        return retrying(mod.ChatAnthropic)(
            api_key=SecretStr(target.secret(target.connection.auth.key)),
            model_name=target.model,
            max_retries=0,  # ``retrying`` does it
            **self.settings_for(target, options),
        )

    def thinking_for(self, target: ModelTarget) -> Style:
        return claude_style(target.model)

    def default_output(self, target: ModelTarget, profile: Mapping[str, Any] | None) -> int:
        """Anthropic's API requires a limit, so Claude gets the most it can write."""
        return claude_output_limit(target.model, context_window(target, profile))

    def discover(self, access: ProviderAccess) -> Discovery:
        """Anthropic's ``/v1/models``: each model's window and output cap."""
        listing = get_json(
            MODELS_URL,
            label="Anthropic",
            headers={
                "x-api-key": access.secret(access.connection.auth.key),
                "anthropic-version": "2023-06-01",
            },
            params={"limit": 1000},
        )
        if listing.problem:
            return Discovery(access.provider, problem=listing.problem, fix=listing.fix)
        return Discovery(access.provider, models=parse_anthropic_models(listing.body))


def parse_anthropic_models(body: dict) -> tuple[DiscoveredModel, ...]:
    """Anthropic's model list; every model it lists, the key can call."""
    return tuple(
        DiscoveredModel(
            id=entry["id"],
            label=entry.get("display_name") or "",
            context_window=entry.get("max_input_tokens"),
            max_output=entry.get("max_tokens"),
            tools=True,
            availability=Availability.AVAILABLE,
        )
        for entry in body.get("data") or []
    )


__all__ = ["AnthropicProvider", "parse_anthropic_models"]
