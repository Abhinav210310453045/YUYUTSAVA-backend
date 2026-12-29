"""Every provider's way of failing is read as what it is.

The errors are the SDKs' own, built the way the SDKs build them, wrapped where they
wrap them. What each one must be read as decides everything after it: whether to
wait, what to say, whether another model would help.
"""

from __future__ import annotations

import unittest
from typing import Any

import anthropic
import httpx
import openai
from botocore import exceptions as aws
from google.api_core import exceptions as google
from google.auth import exceptions as login
from google.genai import errors as genai
from langchain_core.exceptions import ContextOverflowError
from langchain_google_genai.chat_models import _handle_client_error

from yuyutsava.llm.trouble import Kind, read_trouble

REQUEST = httpx.Request("POST", "http://h/v1/x")

#: Claude on Vertex on a new project, as measured on 2026-10-03: a quota of zero.
ZERO_QUOTA = (
    "Error code: 429 - {'error': {'code': 429, 'message': 'Quota exceeded for "
    "aiplatform.googleapis.com/global_online_prediction_requests_per_base_model with base "
    "model: anthropic-claude-haiku-4-5. Please submit a quota increase request. "
    "https://cloud.google.com/vertex-ai/docs/generative-ai/quotas-genai.', "
    "'status': 'RESOURCE_EXHAUSTED'}}"
)


def _answer(cls: type, status: int, body: dict[str, Any], **headers: str) -> Exception:
    """An OpenAI or Anthropic error for an HTTP answer."""
    response = httpx.Response(status, request=REQUEST, headers=headers)
    return cls(f"Error code: {status} - {body}", response=response, body=body)


def _claude(status: int, kind: str, message: str) -> Exception:
    body = {"type": "error", "error": {"type": kind, "message": message}}
    return _answer(anthropic.APIStatusError, status, body)


def _gemini(status: int, name: str, message: str = "m", **more: Any) -> Exception:
    cls = genai.ClientError if status < 500 else genai.ServerError
    return cls(status, {"error": {"code": status, "status": name, "message": message, **more}})


def _wrapped(exc: Exception) -> Exception:
    """The error LangChain raises from *exc* when a call isn't streamed."""
    try:
        _handle_client_error(exc, {"model": "gemini"})
    except Exception as wrapper:  # noqa: BLE001 — the wrapper is what is wanted
        return wrapper
    raise AssertionError("not wrapped")


def _bedrock(status: int, code: str) -> Exception:
    answer = {
        "Error": {"Code": code, "Message": "m"},
        "ResponseMetadata": {"HTTPStatusCode": status},
    }
    return aws.ClientError(answer, "Converse")


class _RawGrpc(Exception):
    """A ``grpc.aio`` error: ``code`` is a method returning a status."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self._name = name

    def code(self) -> Any:
        return type("Status", (), {"name": self._name})()


NEON = "This model requires an eligible paid billing account in a supported region."

CASES: list[tuple[str, Exception, Kind]] = [
    ("OpenAI, busy", _answer(openai.RateLimitError, 429, {"message": "slow"}), Kind.BUSY),
    (
        "OpenAI, no credit",
        _answer(openai.RateLimitError, 429, {"message": "m", "code": "insufficient_quota"}),
        Kind.NO_QUOTA,
    ),
    (
        "Groq, the day's tokens used up",
        _answer(openai.RateLimitError, 429, {"message": "on tokens per day (TPD)"}),
        Kind.NO_QUOTA,
    ),
    ("OpenRouter, no credit", _answer(openai.APIStatusError, 402, {"message": "m"}), Kind.NO_QUOTA),
    (
        "OpenRouter, broke mid-answer",
        openai.APIError("m", request=REQUEST, body={"message": "m", "code": 502}),
        Kind.DOWN,
    ),
    (
        "OpenAI, broke mid-answer",
        openai.APIError("m", request=REQUEST, body={"message": "m", "type": "server_error"}),
        Kind.DOWN,
    ),
    ("OpenAI, unreachable", openai.APIConnectionError(request=REQUEST), Kind.OFFLINE),
    ("OpenAI, too slow", openai.APITimeoutError(REQUEST), Kind.DOWN),
    ("OpenAI, key", _answer(openai.AuthenticationError, 401, {"message": "m"}), Kind.LOGIN),
    (
        "OpenAI, no model",
        _answer(openai.NotFoundError, 404, {"message": "The model `x` does not exist"}),
        Kind.MISSING,
    ),
    ("Claude, busy", _claude(529, "overloaded_error", "Overloaded"), Kind.BUSY),
    # The answer started, so the status was already 200 when it failed.
    ("Claude, busy mid-answer", _claude(200, "overloaded_error", "Overloaded"), Kind.BUSY),
    ("Claude, no model", _claude(404, "not_found_error", "model: claude-x"), Kind.MISSING),
    (
        "Claude, no credit",
        _claude(400, "invalid_request_error", "Your credit balance is too low to use the API."),
        Kind.NO_QUOTA,
    ),
    ("Claude, a bad image", _claude(400, "invalid_request_error", "bad image"), Kind.REJECTED),
    ("Claude on Vertex, no quota", RuntimeError(ZERO_QUOTA), Kind.NO_QUOTA),
    ("Gemini, busy", _gemini(429, "RESOURCE_EXHAUSTED"), Kind.BUSY),
    ("Gemini, busy, wrapped", _wrapped(_gemini(429, "RESOURCE_EXHAUSTED")), Kind.BUSY),
    ("Gemini, unavailable", _gemini(503, "UNAVAILABLE"), Kind.BUSY),
    ("Gemini, broke", _gemini(500, "INTERNAL"), Kind.DOWN),
    ("Gemini, not billed", _gemini(403, "PERMISSION_DENIED", NEON), Kind.REFUSED),
    (
        "Gemini, not billed, wrapped",
        _wrapped(_gemini(403, "PERMISSION_DENIED", NEON)),
        Kind.REFUSED,
    ),
    (
        "Gemini, the day's calls used up",
        _wrapped(
            _gemini(429, "RESOURCE_EXHAUSTED", details=[{"quotaId": "RequestsPerDayPerProject"}])
        ),
        Kind.NO_QUOTA,
    ),
    # AI Studio answers a bad key with 400, not 401.
    ("Gemini, key", _wrapped(_gemini(400, "INVALID_ARGUMENT", "API key not valid.")), Kind.LOGIN),
    (
        "Gemini, no model",
        _wrapped(_gemini(404, "NOT_FOUND", "Publisher Model x was not found")),
        Kind.MISSING,
    ),
    ("Google login", login.RefreshError("Reauthentication is needed"), Kind.LOGIN),
    ("Google client, busy", google.ResourceExhausted("m"), Kind.BUSY),
    ("Google client, slow", google.DeadlineExceeded("m"), Kind.DOWN),
    ("gRPC, busy", _RawGrpc("UNAVAILABLE"), Kind.BUSY),
    (
        "Mistral, busy",
        httpx.HTTPStatusError(
            "Error response 429",
            request=REQUEST,
            response=httpx.Response(429, request=REQUEST, json={"message": "slow down"}),
        ),
        Kind.BUSY,
    ),
    ("httpx, unreachable", httpx.ConnectError("m"), Kind.OFFLINE),
    ("Bedrock, busy", _bedrock(429, "ThrottlingException"), Kind.BUSY),
    ("Bedrock, no access", _bedrock(403, "AccessDeniedException"), Kind.REFUSED),
    ("Bedrock, unreachable", aws.EndpointConnectionError(endpoint_url="x"), Kind.OFFLINE),
    ("Bedrock, no login", aws.NoCredentialsError(), Kind.LOGIN),
    ("too long", ContextOverflowError("prompt is too long"), Kind.TOO_LONG),
]


class EveryProvidersErrors(unittest.TestCase):
    def test_are_read_as_what_they_are(self) -> None:
        for name, exc, kind in CASES:
            with self.subTest(name):
                trouble = read_trouble(exc)
                self.assertIsNotNone(trouble)
                self.assertEqual(trouble.kind, kind)

    def test_only_some_clear_by_waiting(self) -> None:
        clears = {read_trouble(exc).kind for _, exc, _ in CASES if read_trouble(exc).clears}
        self.assertEqual(clears, {Kind.BUSY, Kind.DOWN, Kind.OFFLINE})


class NotTheModel(unittest.TestCase):
    """Another model fixes none of these, so nobody may be offered one."""

    def test_is_nothing(self) -> None:
        for exc in (
            ValueError("tool schema is invalid"),
            TimeoutError(),
            ConnectionError("a tool's own socket"),
            FileNotFoundError("notes.md does not exist"),
            RuntimeError("table todos does not exist"),
        ):
            with self.subTest(repr(exc)):
                self.assertIsNone(read_trouble(exc))

    def test_an_error_that_breaks_when_read_is_nothing_too(self) -> None:
        class Broken(Exception):
            def code(self) -> None:
                raise RuntimeError("no")

        self.assertIsNone(read_trouble(Broken()))


class HowLongToWait(unittest.TestCase):
    def _wait(self, exc: Exception) -> float | None:
        return read_trouble(exc).retry_after

    def test_is_what_the_provider_asked_for(self) -> None:
        def said(message: str) -> Exception:
            return _answer(openai.RateLimitError, 429, {"message": message})

        info = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "8s"}]
        for exc, seconds in (
            (_answer(openai.RateLimitError, 429, {"message": "m"}, **{"retry-after": "3"}), 3.0),
            (_gemini(429, "RESOURCE_EXHAUSTED", details=info), 8.0),
            (_wrapped(_gemini(429, "RESOURCE_EXHAUSTED", details=info)), 8.0),
            (said("Please try again in 7.66s."), 7.66),
            (said("Please try again in 340ms."), 0.34),
            (said("Please try again in 2m5s."), 125.0),
        ):
            with self.subTest(str(exc)):
                self.assertAlmostEqual(self._wait(exc), seconds)

    def test_is_unknown_when_it_said_nothing(self) -> None:
        self.assertIsNone(self._wait(_gemini(503, "UNAVAILABLE", "try again later")))

    def test_an_hour_is_a_no(self) -> None:
        exc = _answer(openai.RateLimitError, 429, {"message": "Please try again in 1h2m3s."})
        self.assertEqual(read_trouble(exc).kind, Kind.NO_QUOTA)


class WhatTheProviderSaid(unittest.TestCase):
    def test_is_its_sentence_and_not_the_dump_around_it(self) -> None:
        for exc in (
            _gemini(403, "PERMISSION_DENIED", NEON),
            _claude(403, "permission_error", NEON),
        ):
            self.assertEqual(read_trouble(exc).said, NEON)
        self.assertEqual(read_trouble(_wrapped(_gemini(403, "PERMISSION_DENIED", NEON))).said, NEON)

    def test_a_long_one_is_cut_at_a_sentence(self) -> None:
        exc = _gemini(403, "PERMISSION_DENIED", f"{NEON} " + "More of the same words. " * 20)
        said = read_trouble(exc).said
        self.assertTrue(said.startswith(NEON))
        self.assertTrue(said.endswith("words."), said)
        self.assertLess(len(said), 230)

    def test_offline_nobody_said_anything(self) -> None:
        self.assertEqual(read_trouble(openai.APIConnectionError(request=REQUEST)).said, "")


class AQuotaOfZero(unittest.TestCase):
    """Vertex gives it the 429 a busy minute gets. Called busy, the user waits forever."""

    def test_says_where_to_raise_it(self) -> None:
        trouble = read_trouble(google.ResourceExhausted(ZERO_QUOTA))
        self.assertEqual(trouble.kind, Kind.NO_QUOTA)
        self.assertEqual(trouble.link, "https://console.cloud.google.com/iam-admin/quotas")

    def test_for_the_project_when_the_error_names_it(self) -> None:
        trouble = read_trouble(RuntimeError(f"{ZERO_QUOTA} on projects/project-4a4a8e80"))
        self.assertTrue(trouble.link.endswith("?project=project-4a4a8e80"))


if __name__ == "__main__":
    unittest.main()
