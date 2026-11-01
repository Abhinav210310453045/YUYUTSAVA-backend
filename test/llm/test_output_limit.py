"""Nothing caps a reply but the owner, and every provider's real request says so.

On 2026-10-31 a chat died seven times over: an agent writing a large artifact
went past the 16,384-token cap, Gemini discarded the unfinished tool call, and
nothing came back. So there is no cap of ours. Claude's API requires a number,
so it gets the most the model can write; Groq's server default is 1,024, so it
keeps a floor; everywhere else the field is left out, or the model's own limit
is stated. ``max_output`` in ``models.toml`` is the only cap.

Models are built through the real factory and read through each SDK's real
request builder, so this checks what would be sent, not what a constructor was
handed. Nothing is sent. A provider whose SDK is not installed is skipped.
"""

from __future__ import annotations

import importlib.util
import unittest
from typing import Any
from unittest import mock

from langchain_core.messages import HumanMessage

from yuyutsava.llm.catalog import claude_output_limit
from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.config.secrets import Secret
from yuyutsava.llm.factory import model_handle
from yuyutsava.llm.providers import bedrock, gemini, vertex
from yuyutsava.llm.providers.registry import provider_for
from yuyutsava.llm.target import ModelTarget, target_for

_KEY = 'auth = { method = "api_key", key = "secret:k" }'
_CONNECTIONS = {
    "anthropic": f'type = "anthropic"\n{_KEY}',
    "azure": f'type = "azure"\nendpoint = "https://e"\n{_KEY}',
    "bedrock": 'type = "bedrock"\nregion = "us-east-1"\nauth = { method = "aws_default_chain" }',
    "cohere": f'type = "cohere"\n{_KEY}',
    "google": f'type = "google"\n{_KEY}',
    "groq": f'type = "groq"\n{_KEY}',
    "mistral": f'type = "mistral"\n{_KEY}',
    "ollama": 'type = "ollama"',
    "openai": f'type = "openai"\n{_KEY}',
    "openai_compatible": f'type = "openai_compatible"\nbase_url = "https://h/v1"\n{_KEY}',
    "openrouter": f'type = "openrouter"\n{_KEY}',
    "vertex": 'type = "vertex"\nproject = "p"\nlocation = "global"\nauth = { method = "adc" }',
}

_QUESTION = [HumanMessage("hello")]


def make_target(provider_type: str, model: str, *, max_output: int | None = None) -> ModelTarget:
    alias = f'[models.it]\nprovider = "p"\nid = "{model}"\n'
    if max_output is not None:
        alias += f"max_output = {max_output}\n"
    text = (
        f'version = 1\n[defaults]\nmodel = "it"\n'
        f"[providers.p]\n{_CONNECTIONS[provider_type]}\n{alias}"
    )
    return target_for(load_text(text), "it", secrets={"secret:k": Secret("k")}, unavailable={})


def _built(target: ModelTarget) -> Any:
    """The real chat model, logged in as nobody."""
    google_login = mock.patch.object(vertex, "google_credentials", return_value=None)
    aws_login = mock.patch.object(
        bedrock, "aws_clients", return_value=(mock.MagicMock(), mock.MagicMock())
    )
    with google_login, aws_login:
        return model_handle(target).model


def sent_limit(model: Any) -> int | None:
    """The reply limit in the request *model* would send, or ``None`` for none."""
    names = {cls.__name__ for cls in type(model).__mro__}
    if "ChatGoogleGenerativeAI" in names:
        return model._prepare_request(_QUESTION)["config"].max_output_tokens
    if "ChatAnthropicVertex" in names:
        return model._format_params(messages=_QUESTION).get("max_tokens")
    if "ChatBedrockConverse" in names:
        return (model._converse_params().get("inferenceConfig") or {}).get("maxTokens")
    if "ChatMistralAI" in names:
        return model._default_params.get("max_tokens")
    if "ChatCohere" in names:
        return getattr(model, "max_tokens", None)
    payload = model._get_request_payload(_QUESTION)
    return payload.get("max_completion_tokens") or payload.get("max_tokens")


def _sdk(*names: str) -> bool:
    return all(importlib.util.find_spec(name) for name in names)


class NoCapOfOurs(unittest.TestCase):
    def test_open_hosts_are_sent_no_limit(self) -> None:
        for provider_type in ("openai_compatible", "openrouter", "ollama", "openai"):
            with self.subTest(provider=provider_type):
                self.assertIsNone(sent_limit(_built(make_target(provider_type, "some/model"))))

    def test_azure_is_sent_no_limit(self) -> None:
        self.assertIsNone(sent_limit(_built(make_target("azure", "deployment"))))

    @unittest.skipUnless(_sdk("langchain_mistralai"), "no Mistral SDK")
    def test_mistral_is_sent_no_limit(self) -> None:
        self.assertIsNone(sent_limit(_built(make_target("mistral", "mistral-large-latest"))))

    @unittest.skipUnless(_sdk("langchain_aws"), "no Bedrock SDK")
    def test_other_bedrock_models_are_sent_no_limit(self) -> None:
        self.assertIsNone(sent_limit(_built(make_target("bedrock", "amazon.nova-pro-v1:0"))))

    def test_vertex_open_models_are_sent_no_limit(self) -> None:
        target = make_target("vertex", "deepseek/deepseek-r1-maas")
        self.assertIsNone(sent_limit(_built(target)))

    def test_groq_keeps_a_floor_because_its_default_is_1024(self) -> None:
        self.assertEqual(sent_limit(_built(make_target("groq", "llama-3.3"))), 8192)


class GeminiGetsItsFullLimit(unittest.TestCase):
    """The model that failed: its limit, not 16,384."""

    def test_on_both_routes(self) -> None:
        for provider_type in ("google", "vertex"):
            with self.subTest(provider=provider_type):
                model = _built(make_target(provider_type, "gemini-3.5-flash"))
                self.assertEqual(sent_limit(model), 65_536)

    def test_a_model_with_no_known_limit_is_sent_none(self) -> None:
        self.assertIsNone(sent_limit(_built(make_target("google", "gemini-99-unheard-of"))))

    def test_only_the_field_that_exists_is_named(self) -> None:
        self.assertIn(gemini.OUTPUT_FIELD, type(_built(make_target("google", "m"))).model_fields)


class ClaudeMustStateANumber(unittest.TestCase):
    """Its API requires one, and the SDKs' fallback is 4,096."""

    @unittest.skipUnless(_sdk("langchain_anthropic"), "no Anthropic SDK")
    def test_a_model_the_sdk_does_not_know_is_not_left_at_4096(self) -> None:
        self.assertEqual(sent_limit(_built(make_target("anthropic", "claude-opus-5-5"))), 60_000)

    @unittest.skipUnless(_sdk("langchain_anthropic"), "no Anthropic SDK")
    def test_a_lower_model_limit_is_respected(self) -> None:
        model = _built(make_target("anthropic", "claude-3-5-haiku-20241022"))
        self.assertEqual(sent_limit(model), 8192)

    @unittest.skipUnless(_sdk("langchain_google_vertexai"), "no Vertex SDK")
    def test_on_vertex_with_a_dated_id(self) -> None:
        model = _built(make_target("vertex", "claude-opus-4-1@20250805"))
        self.assertEqual(sent_limit(model), 32_000)

    @unittest.skipUnless(_sdk("langchain_aws"), "no Bedrock SDK")
    def test_on_bedrock(self) -> None:
        model = _built(make_target("bedrock", "us.anthropic.claude-sonnet-4-5-20250929-v1:0"))
        self.assertEqual(sent_limit(model), 60_000)

    def test_every_route_spelling_finds_the_same_model(self) -> None:
        for model in (
            "claude-opus-4-1",
            "claude-opus-4-1@20250805",
            "us.anthropic.claude-opus-4-1-v1:0",
            "anthropic.claude-opus-4-1-v1",
        ):
            with self.subTest(model=model):
                self.assertEqual(claude_output_limit(model, 200_000), 32_000)

    def test_it_stays_clear_of_the_window(self) -> None:
        """Claude counts input plus ``max_tokens`` against the window."""
        self.assertEqual(claude_output_limit("claude-opus-4-7", 200_000), 60_000)
        self.assertEqual(claude_output_limit("claude-opus-4-7", 1_000_000), 128_000)


class TheOwnersCapIsTheOnlyCap(unittest.TestCase):
    def test_max_output_reaches_every_provider_that_takes_one(self) -> None:
        cases = [
            ("google", "gemini-3.5-flash"),
            ("vertex", "gemini-3.5-flash"),
            ("vertex", "deepseek/deepseek-r1-maas"),
            ("openrouter", "some/model"),
            ("azure", "deployment"),
            ("anthropic", "claude-opus-4-7"),
            ("groq", "llama-3.3"),
        ]
        for provider_type, model in cases:
            with self.subTest(provider=provider_type, model=model):
                target = make_target(provider_type, model, max_output=1234)
                self.assertEqual(sent_limit(_built(target)), 1234)

    def test_cohere_says_it_has_no_field_rather_than_set_an_ignored_one(self) -> None:
        target = make_target("cohere", "command-r", max_output=1234)
        self.assertIsNone(provider_for(target).output_field(target))


class ThisTestCanFail(unittest.TestCase):
    """Negative control: a provider stating a limit is seen, on the wire."""

    def test_a_limit_set_on_the_model_shows_in_the_request(self) -> None:
        model = _built(make_target("openrouter", "some/model"))
        model.max_tokens = 8192
        self.assertEqual(sent_limit(model), 8192)


if __name__ == "__main__":
    unittest.main()
