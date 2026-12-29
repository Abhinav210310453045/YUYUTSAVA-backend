"""What is wrong when a model doesn't answer: any provider's error, read once.

Every provider says "too busy", "not allowed" and "no such model" its own way, and
the SDKs wrap those errors again before they are raised. :func:`read_trouble` reads
them all into one :class:`Trouble`, which is what everything else asks: the retry
layer (will waiting help?), the prompt that offers another model (what do I say?)
and the record of which models work.

Read from the error, never guessed from its class: its HTTP status, the provider's
own code for it (``overloaded_error``, ``ThrottlingException``), the words of its
message. A provider that streams can also answer 200 and send the error afterwards,
where only the code tells.

Anything that isn't a model or its provider failing is ``None``: a broken tool or a
bug is not something another model fixes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from yuyutsava.llm.overflow import is_context_overflow


class Kind(StrEnum):
    """Why a model didn't answer."""

    #: Too many requests, or none to spare.
    BUSY = "busy"
    #: The provider broke or took too long.
    DOWN = "down"
    #: Nothing answered: no network, or a server that isn't running.
    OFFLINE = "offline"
    #: The key or login was not accepted.
    LOGIN = "login"
    #: This account may not use the model: billing, region, permission.
    REFUSED = "refused"
    #: Nothing left to spend on it: a quota of zero, a day's allowance, credit.
    NO_QUOTA = "no_quota"
    #: The provider has no such model where it was asked for.
    MISSING = "missing"
    #: The conversation is longer than the model can read.
    TOO_LONG = "too_long"
    #: The provider would not take this request, for a reason only its words explain.
    REJECTED = "rejected"


#: The kinds that can clear by themselves. The rest need the user.
_CLEARS = frozenset({Kind.BUSY, Kind.DOWN, Kind.OFFLINE})

#: A provider asking for a longer wait than this has said no, not "later".
_TOO_LONG_TO_WAIT_SEC = 600.0


@dataclass(frozen=True)
class Trouble:
    """One failed model call, in terms every surface can use."""

    kind: Kind
    #: The HTTP status, where there was one.
    status: int | None = None
    #: The provider's own sentence, short enough to show; ``""`` when it said nothing readable.
    said: str = ""
    #: How many seconds the provider asked to be left alone for.
    retry_after: float | None = None
    #: Where the user can fix it.
    link: str = ""

    @property
    def clears(self) -> bool:
        """Whether waiting can be enough."""
        return self.kind in _CLEARS


def read_trouble(exc: BaseException) -> Trouble | None:
    """What *exc* says went wrong with the model, or ``None`` if it was something else."""
    link = quota_link(exc)
    kind = Kind.NO_QUOTA if link else _kind(exc)
    if kind is None:
        return None
    retry_after = _retry_after(exc)
    if kind is Kind.BUSY and retry_after is not None and retry_after > _TOO_LONG_TO_WAIT_SEC:
        kind = Kind.NO_QUOTA
    # Offline, nobody answered: any words are the SDK's own.
    said = "" if kind is Kind.OFFLINE else provider_sentence(exc)
    return Trouble(kind, _status(exc), said, retry_after, link)


# --------------------------------------------------------------------------- #
# Which kind                                                                   #
# --------------------------------------------------------------------------- #

#: What providers call their errors, for one that arrives without a useful status.
#: OpenAI-compatible hosts and Anthropic, then Google and gRPC, then AWS.
_CODES: dict[str, Kind] = {
    "rate_limit_error": Kind.BUSY,
    "rate_limit_exceeded": Kind.BUSY,
    "overloaded_error": Kind.BUSY,
    "server_error": Kind.DOWN,
    "api_error": Kind.DOWN,
    "timeout_error": Kind.DOWN,
    "insufficient_quota": Kind.NO_QUOTA,
    "billing_error": Kind.NO_QUOTA,
    "permission_error": Kind.REFUSED,
    "authentication_error": Kind.LOGIN,
    "invalid_api_key": Kind.LOGIN,
    "model_not_found": Kind.MISSING,
    "RESOURCE_EXHAUSTED": Kind.BUSY,
    "UNAVAILABLE": Kind.BUSY,
    "DEADLINE_EXCEEDED": Kind.DOWN,
    "ABORTED": Kind.DOWN,
    "INTERNAL": Kind.DOWN,
    "PERMISSION_DENIED": Kind.REFUSED,
    "UNAUTHENTICATED": Kind.LOGIN,
    "API_KEY_INVALID": Kind.LOGIN,
    "ThrottlingException": Kind.BUSY,
    "TooManyRequestsException": Kind.BUSY,
    "ServiceUnavailableException": Kind.BUSY,
    "ModelNotReadyException": Kind.BUSY,
    "ModelTimeoutException": Kind.DOWN,
    "ModelErrorException": Kind.DOWN,
    "InternalServerException": Kind.DOWN,
    "ServiceQuotaExceededException": Kind.NO_QUOTA,
    "AccessDeniedException": Kind.REFUSED,
    "UnrecognizedClientException": Kind.LOGIN,
    "ExpiredTokenException": Kind.LOGIN,
    "InvalidSignatureException": Kind.LOGIN,
    "ResourceNotFoundException": Kind.MISSING,
}

_STATUSES: dict[int, Kind] = {
    401: Kind.LOGIN,
    402: Kind.NO_QUOTA,
    403: Kind.REFUSED,
    408: Kind.DOWN,
    409: Kind.DOWN,
    429: Kind.BUSY,
    503: Kind.BUSY,
    529: Kind.BUSY,
}

#: Errors with no answer behind them, by class name: the SDKs are optional, and a
#: name costs no import. Only from a package that talks to providers, because a
#: tool's own ``TimeoutError`` is not a model failing.
_NETWORK_PACKAGES = frozenset(
    {"openai", "anthropic", "httpx", "httpcore", "aiohttp", "botocore", "google", "requests"}
)
_NETWORK_ERROR = re.compile(r"Connect|Timeout|Transport|Network|Disconnected|Payload|Protocol")
#: Connected, then waited too long: the provider is slow, not unreachable.
_SLOW = re.compile(r"^(?!.*Connect).*Timeout")
#: A login the SDK itself could not make, before anything was sent.
_LOGIN_ERROR = frozenset(
    {
        "DefaultCredentialsError",
        "RefreshError",
        "NoCredentialsError",
        "PartialCredentialsError",
        "TokenRetrievalError",
        "UnauthorizedSSOTokenError",
        "SSOTokenLoadError",
    }
)

_BAD_KEY = re.compile(
    r"api[ _]key (?:not valid|expired|invalid|not found)|(?:invalid|incorrect) api key", re.I
)
_NO_CREDIT = re.compile(r"credit balance is too low|insufficient (?:credits?|balance)", re.I)
#: A provider saying it has no such model (Vertex, OpenAI-compatible, Anthropic, Bedrock).
_NOT_FOUND = re.compile(
    r"NOT_FOUND|model_not_found|was not found|does not exist|not_found_error"
    r"|ResourceNotFoundException|model .* not found",
    re.IGNORECASE,
)
#: An allowance counted by the day: waiting a minute changes nothing.
_PER_DAY = re.compile(r"PerDay|per day|\bRPD\b|\bTPD\b")


def _kind(exc: BaseException) -> Kind | None:
    text = str(exc)
    if is_context_overflow(exc):
        return Kind.TOO_LONG
    if _BAD_KEY.search(text) or any(type(e).__name__ in _LOGIN_ERROR for e in _chain(exc)):
        return Kind.LOGIN
    if _NO_CREDIT.search(text):
        return Kind.NO_QUOTA
    status = _status(exc)
    kind = next((_CODES[code] for e in _chain(exc) for code in _codes(e) if code in _CODES), None)
    # A code is more exact than a status, except where it only repeats a vaguer one:
    # Google answers a model it won't bill for with 403 and a missing one with 404.
    if kind in (None, Kind.DOWN) and status is not None:
        kind = _STATUSES.get(status) or (Kind.DOWN if status >= 500 else kind)
    if kind is Kind.BUSY and _PER_DAY.search(text):
        return Kind.NO_QUOTA
    if kind not in (None, Kind.MISSING):
        return kind
    # Only where the text is about a model: a tool can fail to find a file.
    if _NOT_FOUND.search(text) and "model" in text.lower():
        return Kind.MISSING
    return _unreachable(exc) or (Kind.REJECTED if status is not None else None)


def _unreachable(exc: BaseException) -> Kind | None:
    for e in _chain(exc):
        package, name = type(e).__module__.partition(".")[0], type(e).__name__
        if package in _NETWORK_PACKAGES and _NETWORK_ERROR.search(name):
            return Kind.DOWN if _SLOW.search(name) else Kind.OFFLINE
    return None


# --------------------------------------------------------------------------- #
# Reading an error                                                             #
# --------------------------------------------------------------------------- #


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """*exc*, then what it was raised from: a wrapper often leaves the facts behind."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__


def _whole(value: Any) -> int | None:
    try:
        return int(value) if value is not None and not callable(value) else None
    except (TypeError, ValueError):
        return None


def _status(exc: BaseException) -> int | None:
    """The first HTTP error status in the chain; the SDKs each keep it somewhere else."""
    for e in _chain(exc):
        response = getattr(e, "response", None)
        found = (
            getattr(e, "status_code", None),
            getattr(e, "code", None),
            getattr(response, "status_code", None),
            _dig(response, "ResponseMetadata", "HTTPStatusCode"),
            _dig(getattr(e, "body", None), "code"),
        )
        for value in found:
            status = _whole(value)
            if status is not None and 400 <= status < 600:
                return status
    return None


def _codes(e: BaseException) -> Iterator[str]:
    """Every name the provider gave this error, most exact first."""
    code = getattr(e, "code", None)
    if callable(code):  # grpc.aio: a method returning a status
        try:
            code = getattr(code(), "name", None)
        except Exception:  # noqa: BLE001 — reading an error must not raise a second one
            code = None
    body = getattr(e, "body", None)
    inner = _dig(body, "error")
    response = getattr(e, "response", None)
    for value in (
        code,
        _dig(inner, "code"),
        _dig(inner, "type"),
        _dig(body, "code"),
        _dig(body, "type"),
        getattr(e, "status", None),
        _dig(response, "Error", "Code"),
        getattr(getattr(e, "grpc_status_code", None), "name", None),
    ):
        if isinstance(value, str):
            yield value


def _dig(value: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(value, Mapping):
            return None
        value = value.get(key)
    return value


_SAID_MAX = 220


def provider_sentence(exc: BaseException) -> str:
    """The provider's own words, which the SDKs print inside a dump of its JSON."""
    for e in _chain(exc):
        body = getattr(e, "body", None)
        for value in (
            _dig(body, "error", "message"),
            _dig(body, "message"),
            _dig(getattr(e, "response", None), "Error", "Message"),
            _said_in_response(e),
            getattr(e, "message", None),
        ):
            if isinstance(value, str) and value.strip() and "{" not in value:
                return _short(value)
    return ""


def _said_in_response(e: BaseException) -> str | None:
    """The message in a plain HTTP error's body (Mistral raises httpx's own)."""
    response = getattr(e, "response", None)
    if type(e).__module__.partition(".")[0] != "httpx" or response is None:
        return None
    try:
        body = json.loads(response.text)
    except Exception:  # noqa: BLE001 — a body unread or not JSON has no sentence in it
        return None
    said = _dig(body, "error", "message") or _dig(body, "message")
    return said if isinstance(said, str) else None


def _short(said: str) -> str:
    """The first line, cut at a sentence when it runs long."""
    line = said.strip().splitlines()[0].strip()
    if len(line) <= _SAID_MAX:
        return line
    end = line.rfind(". ", 0, _SAID_MAX)
    return line[: end + 1] if end > 0 else line[: _SAID_MAX - 1].rstrip() + "…"


_WAIT = re.compile(
    r"(?:try again|retry) (?:in|after) (?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)(ms|s)\b)?", re.I
)


def _retry_after(exc: BaseException) -> float | None:
    """How long the provider asked for: its header, Google's RetryInfo, or its words."""
    for e in _chain(exc):
        headers = getattr(getattr(e, "response", None), "headers", None)
        if headers is not None and hasattr(headers, "get"):
            try:
                return max(0.0, float(headers.get("retry-after") or ""))
            except (TypeError, ValueError):
                pass
        for detail in _dig(getattr(e, "details", None), "error", "details") or ():
            delay = _dig(detail, "retryDelay")
            if isinstance(delay, str) and re.fullmatch(r"[\d.]+s", delay):
                return float(delay[:-1])
    found = _WAIT.search(str(exc))
    if not found or not any(found.groups()):
        return None
    hours, minutes, amount, unit = found.groups()
    seconds = float(amount or 0) / (1000 if unit and unit.lower() == "ms" else 1)
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + seconds


# --------------------------------------------------------------------------- #
# Vertex's quota of zero                                                       #
# --------------------------------------------------------------------------- #

#: Vertex answers a model the project has no quota for, which is every Claude model
#: on a new project, with the 429 a busy minute gets. These words tell them apart.
_QUOTA = re.compile(r"per_base_model|submit a quota increase request", re.IGNORECASE)
_PROJECT = re.compile(r"projects/([a-z][a-z0-9\-]{4,61}[a-z0-9])")


def quota_link(exc: BaseException) -> str:
    """Where to raise the quota *exc* says is missing; ``""`` when it says no such thing."""
    text = str(exc)
    if not _QUOTA.search(text):
        return ""
    project = _PROJECT.search(text)
    query = f"?project={project.group(1)}" if project else ""
    return f"https://console.cloud.google.com/iam-admin/quotas{query}"


__all__ = ["Kind", "Trouble", "provider_sentence", "quota_link", "read_trouble"]
