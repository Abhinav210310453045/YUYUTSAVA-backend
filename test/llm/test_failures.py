"""A failed model call is explained in words a newcomer can act on, on every surface."""

from __future__ import annotations

import unittest

import anthropic
import httpx
import openai
from google.genai import errors

from yuyutsava.llm.failures import (
    ModelGaveUp,
    Words,
    describe_model_failure,
    in_words,
    readable_failure,
    refuses_thinking,
)
from yuyutsava.llm.trouble import Kind, Trouble


class InWords(unittest.TestCase):
    def test_every_kind_names_the_model_or_its_provider(self) -> None:
        for kind in Kind:
            words = in_words(Trouble(kind), model="Gemini 4 Neon", provider="Google")
            with self.subTest(kind):
                self.assertTrue("Gemini 4 Neon" in words.title or "Google" in words.title)
                self.assertNotIn("{", words.title + words.text)

    def test_busy(self) -> None:
        words = in_words(Trouble(Kind.BUSY, 429), model="Gemini 4 Hydrogen", provider="Google")
        self.assertEqual(words.title, "Gemini 4 Hydrogen is busy")
        self.assertEqual(words.text, "Google is getting too many requests right now.")

    def test_a_refusal_quotes_the_provider(self) -> None:
        trouble = Trouble(Kind.REFUSED, 403, "It needs a paid billing account.")
        words = in_words(trouble, model="Gemini 4 Neon", provider="Google")
        self.assertEqual(words.title, "Your account can't use Gemini 4 Neon")
        self.assertEqual(
            words.text,
            'Google says: "It needs a paid billing account." Waiting won\'t fix this.',
        )

    def test_a_model_on_this_computer_is_not_an_internet_problem(self) -> None:
        words = in_words(Trouble(Kind.OFFLINE), provider="Ollama", local=True)
        self.assertEqual(words.line(), "Can't reach Ollama. Is Ollama running on this computer?")

    def test_a_quota_says_where_to_raise_it(self) -> None:
        trouble = Trouble(Kind.NO_QUOTA, 429, link="https://console.example/quotas")
        self.assertIn("https://console.example/quotas", in_words(trouble).text)


def _openai(status: int, cls: type, message: str) -> Exception:
    request = httpx.Request("POST", "http://h/chat/completions")
    body = {"message": message, "code": status}
    raw = f"Error code: {status} - {{'error': {body}}}"
    return cls(raw, response=httpx.Response(status, request=request), body=body)


class WhatAPersonReads(unittest.TestCase):
    """The provider's refusal, never the dump of JSON the SDKs print it in."""

    def test_an_expired_key_says_what_to_do(self) -> None:
        said = readable_failure(_openai(401, openai.AuthenticationError, "API key expired."))
        self.assertTrue(said.startswith("The provider didn't accept your login"), said)
        self.assertIn("Settings", said)
        self.assertNotIn("{", said)

    def test_a_billing_refusal_is_not_called_an_expired_key(self) -> None:
        exc = errors.ClientError(403, {"error": {"message": "Needs paid billing."}})
        said = readable_failure(exc)
        self.assertIn("Needs paid billing.", said)
        self.assertNotIn("key", said)

    def test_a_refusal_it_has_no_words_for_uses_the_providers_own(self) -> None:
        said = readable_failure(_openai(422, openai.UnprocessableEntityError, "Too many tools."))
        self.assertEqual(said, "Too many tools.")

    def test_claude_nests_its_sentence_a_level_deeper(self) -> None:
        request = httpx.Request("POST", "http://h/v1/messages")
        body = {"type": "error", "error": {"type": "not_ok", "message": "No can do."}}
        exc = anthropic.BadRequestError(
            f"Error code: 400 - {body}", response=httpx.Response(400, request=request), body=body
        )
        self.assertEqual(readable_failure(exc), "No can do.")

    def test_gemini_says_it_plainly_already(self) -> None:
        exc = errors.ClientError(400, {"error": {"message": "Bad part.", "status": "INVALID"}})
        self.assertEqual(readable_failure(exc), "Bad part.")

    def test_a_turn_the_user_stopped_says_what_it_was_waiting_for(self) -> None:
        gave_up = ModelGaveUp(Words("Gemini is busy", "Your message is saved."))
        self.assertEqual(readable_failure(gave_up), "Gemini is busy. Your message is saved.")

    def test_anything_else_stays_as_raised(self) -> None:
        self.assertEqual(readable_failure(ValueError("nope")), "Nope")
        self.assertIsNone(describe_model_failure(ValueError("nope")))

    def test_something_with_nothing_to_say_is_still_named(self) -> None:
        self.assertEqual(readable_failure(TimeoutError()), "TimeoutError")


class RefusingToThink(unittest.TestCase):
    def test_is_a_bad_request_about_thinking(self) -> None:
        self.assertTrue(
            refuses_thinking(_openai(400, openai.BadRequestError, "reasoning is not supported"))
        )

    def test_is_not_a_bad_image_or_a_busy_thinker(self) -> None:
        self.assertFalse(refuses_thinking(_openai(400, openai.BadRequestError, "bad image")))
        self.assertFalse(
            refuses_thinking(_openai(429, openai.RateLimitError, "too much thinking, slow down"))
        )


if __name__ == "__main__":
    unittest.main()
