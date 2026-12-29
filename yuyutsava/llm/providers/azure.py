"""Azure OpenAI — ``AzureChatOpenAI``.

A model's ``id`` is the name of its deployment; ``base_model`` on its alias names
the model behind it, which is what usage rows record
(:meth:`~yuyutsava.llm.base.Provider.model_name`). ``AzureChatOpenAI`` is built
from the deployment alone and leaves its own ``model_name`` at ``None``, which is
why the name comes from the target, not the built model.

The only native-SDK provider with no ``require()`` guard: ``AzureChatOpenAI``
ships with ``langchain-openai``, which is already a core dependency.
"""

from __future__ import annotations

from typing import ClassVar

from langchain_core.language_models import BaseChatModel
from langchain_openai import AzureChatOpenAI
from pydantic import SecretStr

from yuyutsava.llm.base import BuildOptions, Provider
from yuyutsava.llm.discovery import Discovery
from yuyutsava.llm.quirks.retrying import retrying
from yuyutsava.llm.target import ModelTarget, ProviderAccess
from yuyutsava.llm.thinking import Style, azure_style


class AzureOpenAIProvider(Provider):
    types: ClassVar[tuple[str, ...]] = ("azure",)

    def build(self, target: ModelTarget, options: BuildOptions) -> BaseChatModel:
        connection = target.connection
        return retrying(AzureChatOpenAI)(
            api_key=SecretStr(target.secret(connection.auth.key)),
            azure_endpoint=connection.endpoint,
            azure_deployment=target.model,
            api_version=connection.api_version,
            stream_usage=True,
            max_retries=0,  # ``retrying`` does it
            **self.settings_for(target, options),
        )

    def thinking_for(self, target: ModelTarget) -> Style:
        return azure_style(self.model_name(target))

    def discover(self, access: ProviderAccess) -> Discovery:
        """Azure lists deployments in the portal, not to an API key: nothing to list here."""
        return Discovery(
            access.provider,
            note=(
                "Azure OpenAI deployments are listed in the Azure portal, not to an API key: add "
                "each under [models] with id = the deployment name, and base_model = the model behind it"
            ),
        )


__all__ = ["AzureOpenAIProvider"]
