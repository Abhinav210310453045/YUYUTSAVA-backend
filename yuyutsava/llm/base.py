"""The provider contract.

A :class:`Provider` owns everything about ONE type of LLM provider that is not
configuration: which optional package to import, how to log in with each login
method the type accepts, how to name its constructor kwargs, which wire-format
quirks its SDK needs corrected, and how to price its models.

Configuration — which provider, where, which model, which login — arrives as a
:class:`~yuyutsava.llm.target.ModelTarget` built from the models config
(docs/architecture/decisions/ADR-005-models-config.md). The split keeps the
dependency one-way: providers read targets, and nothing about a target needs an
SDK to describe.

Adding a provider type = one module here + one entry in ``providers/registry.py``
(and its connection in ``config/schema.py``). Adding a per-provider *concern* =
one method on this ABC **with a default**, which providers override only if it
applies to them.
"""

from __future__ import annotations

import importlib
import importlib.util
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Any, ClassVar

from langchain_core.language_models import BaseChatModel

from yuyutsava.config.installation import installation
from yuyutsava.llm.discovery import Discovery
from yuyutsava.llm.handle import Capability
from yuyutsava.llm.pricing import Price
from yuyutsava.llm.thinking import NO_THINKING, Style, ThinkingLevel

if TYPE_CHECKING:
    from yuyutsava.llm.target import ModelTarget, ProviderAccess


@dataclass(frozen=True)
class BuildOptions:
    """How one call site wants its model, as opposed to which model it is."""

    temperature: float = 0.1
    #: How hard the model thinks. What that means is the provider's to say
    #: (:meth:`Provider.thinking_for`). Internal jobs such as triage build at Off.
    thinking: ThinkingLevel = ThinkingLevel.OFF
    #: Send nothing about thinking, for a model that refused what the map sends.
    plain: bool = False


def require(module: str, *, provider: str, extra: str) -> ModuleType:
    """Import an optional provider SDK, or say how to add it to this install.

    Every native-SDK provider is behind a pip extra, so each one repeated the same
    try/ImportError/RuntimeError block. The dist name in the message is derived
    from the module name (``langchain_google_genai`` → ``langchain-google-genai``),
    which holds for every provider we ship.
    """
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise RuntimeError(
            f"{module.replace('_', '-')} is required for {provider} models. "
            f"Add it with: {installation().add_command(extra)}"
        ) from exc


class Provider(ABC):
    """One type of LLM provider: how to build its chat model, quirks included."""

    #: The connection ``type`` values this provider serves.
    types: ClassVar[tuple[str, ...]] = ()

    #: The package this provider cannot work without and the extra that adds it, for
    #: one that is not in every install.
    needs: ClassVar[tuple[str, str] | None] = None

    #: What callers may rely on for models this provider builds. Empty means
    #: "nothing beyond the base contract" — the common case, and why this is a
    #: default rather than an abstract member.
    capabilities: ClassVar[frozenset[Capability]] = frozenset()

    def missing(self) -> str:
        """The command that adds what this provider needs, or ``""`` when it is here."""
        if self.needs is None or importlib.util.find_spec(self.needs[0]) is not None:
            return ""
        return installation().add_command(self.needs[1])

    def capabilities_for(self, target: ModelTarget) -> frozenset[Capability]:
        """What callers may rely on for *target*'s model: :attr:`capabilities`, unless
        the provider serves models that differ (Vertex's families, Bedrock's)."""
        return self.capabilities

    @abstractmethod
    def build(self, target: ModelTarget, options: BuildOptions) -> BaseChatModel:
        """Construct the chat model for *target*, with this provider's quirks applied."""

    def model_name(self, target: ModelTarget) -> str:
        """The identifier usage rows and the task registry record for *target*'s model.

        The model id, unless the alias says it names a deployment or an inference
        profile, when the model behind it (``base_model``) is the true identifier.
        """
        if target.entry is not None and target.entry.base_model:
            return target.entry.base_model
        return target.model

    def provider_name(self, target: ModelTarget) -> str:
        """Which provider this is, for the handle, usage rows and logs: its type."""
        return target.type

    def thinking_for(self, target: ModelTarget) -> Style:
        """How *target*'s model is asked to think. By default nothing is sent."""
        return NO_THINKING

    def style_of(self, target: ModelTarget, options: BuildOptions) -> Style:
        """The style this build uses: the map's, less what the model refused."""
        style = self.thinking_for(target)
        return style.plain() if options.plain else style

    def settings_for(
        self, target: ModelTarget, options: BuildOptions, *, within: str | None = None
    ) -> dict[str, Any]:
        """The constructor kwargs every provider builds with: temperature and thinking.

        The map says whether the model takes a ``temperature``, so no provider
        decides that alone. *within* names the SDK field to put the thinking
        settings in, for an SDK that has no fields of its own for them.
        """
        style = self.style_of(target, options)
        request = style.request(options.thinking)
        settings: dict[str, Any] = {"temperature": options.temperature} if style.temperature else {}
        if within is not None:
            return {**settings, within: request} if request else settings
        return {**settings, **request}

    def output_field(self, target: ModelTarget) -> str | None:
        """The SDK field that bounds one reply, or ``None`` when the SDK honours none."""
        return "max_tokens"

    def output_limit(self, target: ModelTarget, profile: Mapping[str, Any] | None) -> int | None:
        """The most one reply of *target*'s model may hold; ``None`` sends no limit.

        No limit is ours to choose: a model writes as much as it needs, up to what
        it can. The owner's ``max_output`` is the only cap, and otherwise only a
        provider that cannot go without a number states one. *profile* is the built
        model's ``.profile``.
        """
        if target.entry is not None and target.entry.max_output:
            return target.entry.max_output
        return self.default_output(target, profile)

    def default_output(self, target: ModelTarget, profile: Mapping[str, Any] | None) -> int | None:
        """The limit to state when the owner set none: by default, none at all."""
        return None

    def discover(self, access: ProviderAccess) -> Discovery:
        """The models *access* can use, and whether each one can be called now.

        Listing needs a working login, so an answer without a problem is also
        the check that the login works. The default — for a provider with no
        listing endpoint — lists nothing and says so. Called off the event loop;
        makes network requests; never raises.
        """
        return Discovery(
            access.provider, note="this provider has no model list; add model ids under [models]"
        )

    def live_price(self, target: ModelTarget) -> Price | None:
        """*target*'s current price from the provider itself, when it publishes one.

        ``None`` — the default — means the provider has no price API, so the
        static table and the user's overrides are the source. Called off the event
        loop; may make a network request; never raises.
        """
        return None


__all__ = ["BuildOptions", "Provider", "require"]
