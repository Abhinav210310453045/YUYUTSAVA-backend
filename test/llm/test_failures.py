"""A failed model call is explained in terms the reader can act on (design rule 15).

The one that matters most: Vertex answers a model the project has no quota for
with the same 429 a busy minute gets. Called "provider busy", the user resends
forever; it needs a quota increase.
"""

from __future__ import annotations

import unittest

import anthropic
import httpx
import openai
from google.api_core import exceptions as g
from google.genai import errors
from langchain_core.exceptions import ContextOverflowError

from yuyutsava.llm.failures import describe_model_failure, quota_refusal, readable_failure

#: Claude on Vertex at `global` on a new project, as measured on 2026-10-03.
ZERO_QUOTA = (
    "Error code: 429 - {'error': {'code': 429, 'message': 'Quota exceeded for "
    "aiplatform.googleapis.com/global_online_prediction_requests_per_base_model with base "
    "model: anthropic-claude-haiku-4-5. Please submit a quota increase request. "
    "https://cloud.google.com/vertex-ai/docs/generative-ai/quotas-genai.', "
    "'status': 'RESOURCE_EXHAUSTED'}}"
)


class AQuotaRefusal(unittest.TestCase):
    def test_names_the_model_and_where_to_raise_it(self) -> None:
        refusal = quota_refusal(RuntimeError(ZERO_QUOTA))
        self.assertIsNotNone(refusal)
        self.assertEqual(refusal.base_model, "anthropic-claude-haiku-4-5")
        said = describe_model_failure(RuntimeError(ZERO_QUOTA))
        self.assertIn("no quota for anthropic-claude-haiku-4-5", said)
        self.assertIn("console.cloud.google.com/iam-admin/quotas", said)
        self.assertNotIn("busy", said)

    def test_is_not_called_busy_even_as_a_retried_kind(self) -> None:
        said = describe_model_failure(g.ResourceExhausted(ZERO_QUOTA))
        self.assertTrue(said.startswith("no quota"), said)

    def test_carries_the_project_when_the_error_names_it(self) -> None:
        refusal = quota_refusal(
            RuntimeError(f"{ZERO_QUOTA} on projects/project-4a4a8e80-a32c-4e1c-879")
        )
        self.assertIn("?project=project-4a4a8e80-a32c-4e1c-879", refusal.link)


class TheOthers(unittest.TestCase):
    def test_a_busy_provider(self) -> None:
        said = describe_model_failure(g.ServiceUnavailable("try later"))
        self.assertTrue(said.startswith("provider busy (503)"), said)

    def test_a_busy_genai_backend(self) -> None:
        from google.genai import errors

        said = describe_model_failure(errors.ServerError(503, {"error": {"message": "busy"}}))
        self.assertTrue(said.startswith("provider busy (503)"), said)

    def test_too_long_even_summarized(self) -> None:
        self.assertIn("window", describe_model_failure(ContextOverflowError("too long")))

    def test_a_model_the_provider_does_not_serve_there(self) -> None:
        said = describe_model_failure(
            RuntimeError(
                "Error calling model 'gemini-3.5-flash-lite' (NOT_FOUND): 404 NOT_FOUND. "
                "Publisher Model projects/p/locations/asia-south1/publishers/google/models/"
                "gemini-3.5-flash-lite was not found"
            )
        )
        self.assertIn("does not serve gemini-3.5-flash-lite", said)
        self.assertIn("yuyutsava models alias", said)

    def test_something_else_that_does_not_exist_is_not_a_model(self) -> None:
        self.assertIsNone(describe_model_failure(RuntimeError("table todos does not exist")))

    def test_anything_else_is_left_to_the_caller(self) -> None:
        self.assertIsNone(describe_model_failure(ValueError("tool schema is invalid")))


class WhatAPersonReads(unittest.TestCase):
    """The provider's refusal, never the dump of JSON the SDKs print it in."""

    def _openai(self, status: int, cls: type, message: str) -> Exception:
        request = httpx.Request("POST", "http://h/chat/completions")
        body = {"message": message, "code": status}
        raw = f"Error code: {status} - {{'error': {body}}}"
        return cls(raw, response=httpx.Response(status, request=request), body=body)

    def test_an_expired_key_says_what_to_do(self) -> None:
        said = readable_failure(self._openai(401, openai.AuthenticationError, "API key expired."))
        self.assertTrue(said.startswith("The provider did not accept this login"))
        self.assertIn("Settings", said)
        self.assertNotIn("{", said)

    def test_a_refusal_it_has_no_words_for_uses_the_providers_own(self) -> None:
        said = readable_failure(
            self._openai(422, openai.UnprocessableEntityError, "Too many tools.")
        )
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

    def test_anything_else_stays_as_raised(self) -> None:
        self.assertEqual(readable_failure(ValueError("nope")), "Nope")

    def test_something_with_nothing_to_say_is_still_named(self) -> None:
        self.assertEqual(readable_failure(TimeoutError()), "TimeoutError")


if __name__ == "__main__":
    unittest.main()
