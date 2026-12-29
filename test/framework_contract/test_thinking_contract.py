"""Every route, every level, through the real SDK's request builder.

The map in ``llm/thinking/models.py`` is only as good as what reaches the wire. An
SDK that renames a field drops the setting without an error, and the model quietly
stops thinking, or a request carries a pair its provider refuses with a 400.

Each case builds the real model through the real factory and reads what its own
request builder would send. Nothing is sent. Every rule below comes from the
provider's docs, and each is a reason a chat would otherwise have died:

- Gemini refuses ``thinking_level`` with ``thinking_budget``.
- Claude 4.7 and later refuse ``temperature``, and Claude 4.6 and later refuse
  ``budget_tokens``.
- Claude's effort goes in ``output_config``, never in ``thinking``.
- Anthropic's ``budget_tokens`` must stay under ``max_tokens``.
- A model with no row is sent nothing about thinking.
"""

from __future__ import annotations

import importlib.util
import unittest
from typing import Any
from unittest import mock

import pytest
from langchain_core.messages import HumanMessage

from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.config.secrets import Secret
from yuyutsava.llm.factory import model_handle
from yuyutsava.llm.providers import bedrock, vertex
from yuyutsava.llm.target import ModelTarget, target_for
from yuyutsava.llm.thinking import LEVELS, ThinkingLevel

_KEY = 'auth = { method = "api_key", key = "secret:k" }'
_CONNECTIONS = {
    "anthropic": f'type = "anthropic"\n{_KEY}',
    "azure": f'type = "azure"\nendpoint = "https://e"\n{_KEY}',
    "bedrock": 'type = "bedrock"\nregion = "us-east-1"\nauth = { method = "aws_default_chain" }',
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


def target_of(provider_type: str, model: str) -> ModelTarget:
    text = f'version = 1\n[defaults]\nmodel = "p/{model}"\n[providers.p]\n{_CONNECTIONS[provider_type]}\n'
    return target_for(
        load_text(text), f"p/{model}", secrets={"secret:k": Secret("k")}, unavailable={}
    )


def built(provider_type: str, model: str, level: ThinkingLevel) -> Any:
    target = target_of(provider_type, model)
    with (
        mock.patch.object(vertex, "google_credentials", return_value=None),
        mock.patch.object(
            bedrock, "aws_clients", return_value=(mock.MagicMock(), mock.MagicMock())
        ),
    ):
        return model_handle(target, thinking=level).model


def sent(model: Any) -> dict[str, Any]:
    """What *model*'s own request builder would send, as a dict of its fields."""
    names = {cls.__name__ for cls in type(model).__mro__}
    if "ChatGoogleGenerativeAI" in names:
        config = model._prepare_request(_QUESTION)["config"]
        thinking = config.thinking_config
        return {
            "temperature": config.temperature,
            "thinking_level": getattr(thinking.thinking_level, "value", None) if thinking else None,
            "thinking_budget": thinking.thinking_budget if thinking else None,
            "include_thoughts": thinking.include_thoughts if thinking else None,
        }
    if "ChatAnthropicVertex" in names:
        return model._format_params(messages=_QUESTION)
    if "ChatBedrockConverse" in names:
        params = model._converse_params()
        return {
            **(params.get("additionalModelRequestFields") or {}),
            "temperature": (params.get("inferenceConfig") or {}).get("temperature"),
        }
    if "ChatMistralAI" in names:
        return model._default_params
    return model._get_request_payload(_QUESTION)


def _installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


#: (route, its SDK's module, provider type, a model)
_GEMINI = [
    ("gemini on vertex", "vertex", "gemini-3.5-flash"),
    ("gemini on ai studio", "google", "gemini-3.5-flash"),
]
_CLAUDE = [
    ("anthropic", "anthropic", "claude-opus-4-7"),
    ("vertex", "vertex", "claude-opus-4-7"),
    ("bedrock", "bedrock", "us.anthropic.claude-opus-4-7-v1:0"),
]
_NEEDS = {
    "anthropic": "langchain_anthropic",
    "bedrock": "langchain_aws",
    "mistral": "langchain_mistralai",
    "vertex": "langchain_google_vertexai",
    "google": "langchain_google_genai",
}


def _skip_if_missing(provider_type: str) -> None:
    needed = _NEEDS.get(provider_type)
    if needed and not _installed(needed):
        pytest.skip(f"{needed} is not installed")


class Gemini(unittest.TestCase):
    def test_levels_on_both_routes(self) -> None:
        expected = {
            ThinkingLevel.OFF: ("MINIMAL", False),
            ThinkingLevel.LOW: ("LOW", True),
            ThinkingLevel.MEDIUM: ("MEDIUM", True),
            ThinkingLevel.HIGH: ("HIGH", True),
            ThinkingLevel.MAX: ("HIGH", True),
        }
        for route, provider_type, model in _GEMINI:
            for level, (word, thoughts) in expected.items():
                with self.subTest(route=route, level=level):
                    fields = sent(built(provider_type, model, level))
                    self.assertEqual(fields["thinking_level"], word)
                    self.assertEqual(bool(fields["include_thoughts"]), thoughts)

    def test_a_level_and_a_budget_never_travel_together(self) -> None:
        for level in LEVELS:
            fields = sent(built("google", "gemini-3.5-flash", level))
            self.assertIsNone(fields["thinking_budget"])
            fields = sent(built("google", "gemini-2.5-flash", level))
            self.assertIsNone(fields["thinking_level"])

    def test_25_takes_budgets(self) -> None:
        self.assertEqual(
            sent(built("google", "gemini-2.5-flash", ThinkingLevel.OFF))["thinking_budget"], 0
        )
        self.assertEqual(
            sent(built("google", "gemini-2.5-pro", ThinkingLevel.MAX))["thinking_budget"], 32_768
        )

    def test_a_model_from_before_thinking_is_sent_nothing(self) -> None:
        fields = sent(built("google", "gemini-2.0-flash", ThinkingLevel.HIGH))
        self.assertIsNone(fields["thinking_level"])
        self.assertIsNone(fields["thinking_budget"])

    def test_it_keeps_its_temperature(self) -> None:
        self.assertIsNotNone(
            sent(built("google", "gemini-3.5-flash", ThinkingLevel.HIGH))["temperature"]
        )


class Claude(unittest.TestCase):
    def test_every_route_sends_the_same_thing(self) -> None:
        for route, provider_type, model in _CLAUDE:
            _skip_if_missing(provider_type)
            with self.subTest(route=route):
                fields = sent(built(provider_type, model, ThinkingLevel.HIGH))
                self.assertEqual(fields["thinking"], {"type": "adaptive", "display": "summarized"})
                self.assertEqual(fields["output_config"], {"effort": "high"})

    def test_no_route_sends_a_temperature(self) -> None:
        for route, provider_type, model in _CLAUDE:
            _skip_if_missing(provider_type)
            for level in LEVELS:
                with self.subTest(route=route, level=level):
                    self.assertIsNone(sent(built(provider_type, model, level)).get("temperature"))

    def test_effort_never_goes_inside_thinking(self) -> None:
        for level in LEVELS:
            fields = sent(built("anthropic", "claude-opus-4-7", level))
            self.assertNotIn("effort", fields["thinking"])

    def test_off_stops_a_model_that_can_stop(self) -> None:
        fields = sent(built("anthropic", "claude-opus-4-7", ThinkingLevel.OFF))
        self.assertEqual(fields["thinking"], {"type": "disabled"})
        self.assertNotIn("output_config", fields)

    def test_a_model_that_refuses_disabled_is_never_sent_it(self) -> None:
        fields = sent(built("anthropic", "claude-opus-5-5", ThinkingLevel.OFF))
        self.assertEqual(fields["thinking"]["type"], "adaptive")
        self.assertEqual(fields["output_config"], {"effort": "low"})

    def test_sonnet_55_uses_its_own_off(self) -> None:
        fields = sent(built("anthropic", "claude-sonnet-5-5", ThinkingLevel.OFF))
        self.assertEqual(fields["thinking"], {"type": "between_tools"})

    def test_budgets_stay_under_the_output_limit(self) -> None:
        for model in ("claude-opus-4-1", "claude-sonnet-4-5", "claude-3-7-sonnet-20250219"):
            for level in (ThinkingLevel.HIGH, ThinkingLevel.MAX):
                with self.subTest(model=model, level=level):
                    fields = sent(built("anthropic", model, level))
                    self.assertLess(fields["thinking"]["budget_tokens"], fields["max_tokens"])

    def test_a_model_from_before_thinking_is_sent_nothing_and_keeps_its_temperature(self) -> None:
        fields = sent(built("anthropic", "claude-3-5-haiku-20241022", ThinkingLevel.HIGH))
        self.assertNotIn("thinking", fields)
        self.assertIsNotNone(fields.get("temperature"))


class OpenAICompatible(unittest.TestCase):
    def test_openrouter(self) -> None:
        cases = {
            ThinkingLevel.OFF: {"enabled": False},
            ThinkingLevel.MEDIUM: {"effort": "medium"},
            ThinkingLevel.MAX: {"effort": "max"},
        }
        for level, reasoning in cases.items():
            with self.subTest(level=level):
                fields = sent(built("openrouter", "google/gemini-3.8-flash", level))
                self.assertEqual(fields["extra_body"]["reasoning"], reasoning)

    def test_openrouter_claude_has_no_temperature_and_gemini_does(self) -> None:
        claude = sent(built("openrouter", "anthropic/claude-sonnet-5.5", ThinkingLevel.HIGH))
        gemini = sent(built("openrouter", "google/gemini-3.8-flash", ThinkingLevel.HIGH))
        self.assertNotIn("temperature", claude)
        self.assertIn("temperature", gemini)

    def test_ollama(self) -> None:
        self.assertEqual(
            sent(built("ollama", "qwen3", ThinkingLevel.OFF))["reasoning_effort"], "none"
        )
        self.assertEqual(
            sent(built("ollama", "qwen3", ThinkingLevel.MAX))["reasoning_effort"], "max"
        )

    def test_openai_reasons_on_the_responses_api(self) -> None:
        model = built("openai", "gpt-5.5", ThinkingLevel.HIGH)
        fields = sent(model)
        self.assertEqual(fields["reasoning"], {"effort": "high", "summary": "auto"})
        self.assertEqual(fields["include"], ["reasoning.encrypted_content"])
        self.assertIs(fields["store"], False)
        self.assertNotIn("temperature", fields)
        self.assertTrue(model._use_responses_api(fields))

    def test_a_model_with_no_row_is_sent_nothing(self) -> None:
        for provider_type, model in (
            ("openai", "gpt-4o"),
            ("openai_compatible", "some-local-model"),
            ("groq", "llama-3.3"),
        ):
            with self.subTest(provider=provider_type):
                fields = sent(built(provider_type, model, ThinkingLevel.HIGH))
                self.assertNotIn("reasoning_effort", fields)
                self.assertNotIn("reasoning", fields)
                self.assertNotIn("extra_body", fields)
                self.assertIn("temperature", fields)

    def test_azure_takes_an_effort(self) -> None:
        target = target_of("azure", "gpt-5.5")
        model = model_handle(target, thinking=ThinkingLevel.HIGH).model
        self.assertEqual(sent(model)["reasoning_effort"], "high")


class Mistral(unittest.TestCase):
    def test_it_goes_through_model_kwargs(self) -> None:
        _skip_if_missing("mistral")
        fields = sent(built("mistral", "mistral-large-4-0", ThinkingLevel.HIGH))
        self.assertEqual(fields["reasoning_effort"], "high")


class TheLevelYouDidNotChoose(unittest.TestCase):
    def test_a_model_thinks_at_medium_unless_told(self) -> None:
        target = target_of("google", "gemini-3.5-flash")
        fields = sent(model_handle(target).model)
        self.assertEqual(fields["thinking_level"], "MEDIUM")


if __name__ == "__main__":
    unittest.main()
