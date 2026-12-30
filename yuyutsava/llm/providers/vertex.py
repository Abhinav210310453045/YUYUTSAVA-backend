"""Google Vertex AI — Gemini, Claude and open models in one Google Cloud project.

Which family serves a model is :attr:`ModelTarget.family` — the alias's
``family``, or read from the id:

* ``claude-…`` — **Claude**, through ``ChatAnthropicVertex``;
* ``<publisher>/<name>-maas`` — an **open model** (Model as a Service), through
  ``ChatOpenAI`` at Vertex's OpenAI-compatible endpoint;
* anything else — **Gemini**, through the shared Gemini builder.

Open models do not go through LangChain's own MaaS classes: those accept a fixed
list of models, build an invalid host for ``global`` and keep a token fetched at
construction until it expires. Here ``api_key`` is a token function
``ChatOpenAI`` calls on every request — in an executor thread for async calls, so
a token refresh never blocks the event loop
(``test/framework_contract/test_vertex_model_garden_contract.py``).

Each family logs in with a ``google.auth`` credentials object built from the
provider's login (ADC, a service-account key file, or an access token), never
through the environment.
"""

from __future__ import annotations

import functools
import os
import threading
import warnings
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, ClassVar

import httpx
from langchain_core.language_models import BaseChatModel

from yuyutsava.llm.base import BuildOptions, Provider, require
from yuyutsava.llm.catalog import claude_output_limit, context_window
from yuyutsava.llm.discovery import Availability, DiscoveredModel, Discovery
from yuyutsava.llm.handle import Capability
from yuyutsava.llm.providers.gemini import OUTPUT_FIELD, build_gemini, gemini_output
from yuyutsava.llm.providers.listing import LISTING_TIMEOUT_SECONDS, Listing, get_json
from yuyutsava.llm.providers.openai_compat import build_chat_openai
from yuyutsava.llm.quirks.retrying import retrying
from yuyutsava.llm.target import ModelTarget, ProviderAccess
from yuyutsava.llm.thinking import NO_THINKING, Style, claude_style, gemini_style

_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
#: The start of google-auth's warning for a user login with no quota project.
_NO_QUOTA_PROJECT = "Your application has authenticated using end user credentials"

#: Publishers whose open models Vertex serves as a service (ids ending ``-maas``).
#: Listing checks each; a model from a publisher not here can still be added by id.
MAAS_PUBLISHERS = (
    "openai",
    "meta",
    "deepseek-ai",
    "qwen",
    "mistralai",
    "moonshotai",
    "zai-org",
    "minimaxai",
)
#: Words in a Gemini model's name that mark it as something other than a chat model.
_NOT_CHAT = (
    "embedding",
    "tts",
    "image",
    "live",
    "transcribe",
    "translate",
    "computer-use",
    "native-audio",
)
_GARDEN_URL = "https://us-central1-aiplatform.googleapis.com/v1beta1/publishers/{publisher}/models"
_QUOTA_URL = (
    "https://cloudquotas.googleapis.com/v1/projects/{project}/locations/global/services/"
    "aiplatform.googleapis.com/quotaInfos/GlobalOnlinePredictionRequestsPerMinutePerProjectPerBaseModel"
)
_LOGIN_FIX = "run `gcloud auth application-default login`, or check the service-account key file"
#: Asks whether a location serves a Gemini model. ``countTokens`` costs nothing,
#: and answers 404 exactly where a call would (measured: ``gemini-3.5-flash-lite``
#: is served at ``global`` but not in ``asia-south1``, 2026-10-04).
_COUNT_URL = "https://{host}/v1/projects/{project}/locations/{location}/publishers/google/models/{model}:countTokens"
_PROBE = {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]}
#: Model Garden is listed one publisher at a time; these run at once.
_LISTING_WORKERS = 6
_EXTRA = "vertex"


#: Locations that span several regions. Google serves these at a host of their own.
MULTI_REGIONS = frozenset({"us", "eu"})


def vertex_host(location: str) -> str:
    """The host that serves *location*: Google has one form for each kind (measured 2026-12-30)."""
    if location == "global":
        return "aiplatform.googleapis.com"
    if location in MULTI_REGIONS:
        return f"aiplatform.{location}.rep.googleapis.com"
    return f"{location}-aiplatform.googleapis.com"


def google_credentials(target: ProviderAccess) -> Any:
    """A ``google.auth`` credentials object for the provider's login."""
    auth = target.connection.auth
    if auth.method == "adc":
        return _adc_credentials(_adc_file_version())
    if auth.method == "service_account":
        accounts = require("google.oauth2.service_account", provider="Vertex AI", extra=_EXTRA)
        path = Path(auth.key_file).expanduser()
        return accounts.Credentials.from_service_account_file(str(path), scopes=_SCOPES)
    oauth = require("google.oauth2.credentials", provider="Vertex AI", extra=_EXTRA)
    return oauth.Credentials(token=target.secret(auth.token))


def _adc_file_version() -> tuple[str, float]:
    """The login file application-default credentials come from, and when it last changed."""
    path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if not path:
        config = os.environ.get("CLOUDSDK_CONFIG") or os.path.join(
            os.path.expanduser("~"), ".config", "gcloud"
        )
        path = os.path.join(config, "application_default_credentials.json")
    try:
        return path, os.stat(os.path.expanduser(path)).st_mtime
    except OSError:
        return path, 0.0


@functools.lru_cache(maxsize=4)
def _adc_credentials(version: tuple[str, float]) -> Any:
    """Application-default credentials, looked up once per login file version.

    ``google.auth.default()`` runs ``gcloud config get-value project`` as a
    subprocess on every call with a user login (~0.25 s) — once per model built,
    three at a chat's start. One object serves every model: it refreshes its
    own token, and :func:`token_source` serialises refreshes. A new login
    (``gcloud auth application-default login``) changes the file, and so the key.
    """
    google_auth = require("google.auth", provider="Vertex AI", extra=_EXTRA)
    with warnings.catch_warnings():
        # A gcloud user login carries no quota project, and google-auth warns
        # about it on every lookup. Vertex bills the project in the request URL
        # either way; setting a quota project would add a serviceusage
        # permission not every Vertex user has.
        warnings.filterwarnings("ignore", message=_NO_QUOTA_PROJECT, category=UserWarning)
        credentials, _project = google_auth.default(scopes=_SCOPES)
    return credentials


def token_source(credentials: Any) -> Callable[[], str]:
    """A function returning a valid access token, refreshing it only when needed."""
    transport = require("google.auth.transport.requests", provider="Vertex AI", extra=_EXTRA)
    lock = threading.Lock()

    def token() -> str:
        with lock:
            if not credentials.valid:
                credentials.refresh(transport.Request())
            return credentials.token

    return token


def maas_endpoint(project: str, location: str) -> str:
    """Vertex's OpenAI-compatible endpoint for *project* in *location*."""
    host = vertex_host(location)
    return f"https://{host}/v1/projects/{project}/locations/{location}/endpoints/openapi"


class VertexProvider(Provider):
    types: ClassVar[tuple[str, ...]] = ("vertex",)
    needs: ClassVar[tuple[str, str] | None] = ("langchain_google_vertexai", _EXTRA)
    # Gemini's client binds to the loop that first drives it; every family is kept
    # one-instance-per-loop for one rule — see quirks/loop_affinity.
    capabilities = frozenset({Capability.LOOP_AFFINE})

    def capabilities_for(self, target: ModelTarget) -> frozenset[Capability]:
        """Claude here takes Anthropic's prompt-caching setting; Gemini and open models do not."""
        if target.family == "anthropic":
            return self.capabilities | {Capability.CACHE_CONTROL_KWARG}
        return self.capabilities

    def build(self, target: ModelTarget, options: BuildOptions) -> BaseChatModel:
        family = target.family
        if family == "anthropic":
            return self._claude(target, options)
        if family == "maas":
            return self._open_model(target, options)
        # Google's library takes any location but global for a single region.
        spans = target.location in MULTI_REGIONS
        address = {"base_url": f"https://{vertex_host(target.location)}/"} if spans else {}
        return build_gemini(
            target,
            self.settings_for(target, options),
            vertexai=True,
            project=target.connection.project,
            location=target.location,
            credentials=google_credentials(target),
            **address,
        )

    def thinking_for(self, target: ModelTarget) -> Style:
        """Open models are sent nothing: Vertex does not say which of them take it."""
        if target.family == "anthropic":
            return claude_style(target.model)
        return gemini_style(target.model) if target.family == "gemini" else NO_THINKING

    def output_field(self, target: ModelTarget) -> str | None:
        return "max_tokens" if target.family == "maas" else OUTPUT_FIELD

    def default_output(self, target: ModelTarget, profile: Mapping[str, Any] | None) -> int | None:
        """Claude's API requires a limit and its SDK falls back to 4,096 on a dated id."""
        if target.family == "anthropic":
            return claude_output_limit(target.model, context_window(target, profile))
        return gemini_output(profile) if target.family == "gemini" else None

    def _claude(self, target: ModelTarget, options: BuildOptions) -> BaseChatModel:
        garden = require(
            "langchain_google_vertexai.model_garden", provider="Claude on Vertex", extra=_EXTRA
        )
        return retrying(garden.ChatAnthropicVertex)(
            model_name=target.model,
            max_retries=0,  # ``retrying`` does it
            project=target.connection.project,
            location=target.location,
            credentials=google_credentials(target),
            **self.settings_for(target, options, within="model_kwargs"),
        )

    def _open_model(self, target: ModelTarget, options: BuildOptions) -> BaseChatModel:
        return build_chat_openai(
            target,
            self.settings_for(target, options),
            self.thinking_for(target),
            base_url=maas_endpoint(target.connection.project, target.location),
            api_key=token_source(google_credentials(target)),
        )

    def discover(self, access: ProviderAccess) -> Discovery:
        """Gemini, Claude and open models in Model Garden, with Claude's quota checked.

        Every request names the provider's project as the quota project: a gcloud
        user login has none, and listing endpoints carry no project of their own.
        """
        google_exceptions = require("google.auth.exceptions", provider="Vertex AI", extra=_EXTRA)
        try:
            token = token_source(google_credentials(access))()
        except google_exceptions.DefaultCredentialsError:
            return Discovery(access.provider, problem="no Google login was found", fix=_LOGIN_FIX)
        except (google_exceptions.RefreshError, OSError) as exc:
            return Discovery(
                access.provider, problem=f"Google refused the login: {exc}", fix=_LOGIN_FIX
            )
        project = access.connection.project
        headers = {"Authorization": f"Bearer {token}", "x-goog-user-project": project}
        publishers = ("google", "anthropic", *MAAS_PUBLISHERS)
        with ThreadPoolExecutor(max_workers=_LISTING_WORKERS) as pool:
            quotas = pool.submit(_base_model_quotas, headers, project)
            listings = dict(
                zip(publishers, pool.map(lambda p: _garden(headers, p), publishers), strict=True)
            )
        if listings["google"].problem:
            return Discovery(
                access.provider, problem=listings["google"].problem, fix=listings["google"].fix
            )
        location = access.connection.location
        names = gemini_names(listings["google"].body)
        served = _served(headers, project, location, names)
        models = [*vertex_gemini_models(listings["google"].body, served, location)]
        if not listings["anthropic"].problem:
            models += vertex_claude_models(listings["anthropic"].body, quotas.result())
        for publisher in MAAS_PUBLISHERS:
            if not listings[publisher].problem:
                models += vertex_open_models(publisher, listings[publisher].body)
        return Discovery(access.provider, models=tuple(models))


def _garden(headers: dict[str, str], publisher: str) -> Listing:
    """Every model *publisher* has in Model Garden, all pages."""
    models: list[dict[str, Any]] = []
    params: dict[str, Any] = {"pageSize": 200, "view": "PUBLISHER_MODEL_VIEW_BASIC"}
    while True:
        page = get_json(
            _GARDEN_URL.format(publisher=publisher),
            label="Vertex AI",
            headers=headers,
            params=params,
        )
        if page.problem:
            return page
        models += page.body.get("publisherModels", [])
        token = page.body.get("nextPageToken")
        if not token:
            return Listing(body={"publisherModels": models})
        params["pageToken"] = token


def _base_model_quotas(headers: dict[str, str], project: str) -> dict[str, int] | None:
    """Requests-per-minute quota per base model at ``global``; ``None`` if it cannot be read."""
    listing = get_json(_QUOTA_URL.format(project=project), label="Cloud Quotas", headers=headers)
    if listing.problem:
        return None
    return quota_values(listing.body)


def quota_values(body: dict[str, Any]) -> dict[str, int]:
    """``base_model → quota`` from a Cloud Quotas ``quotaInfo``.

    A value left out is zero — the API drops a zero, as protobuf JSON does — and
    ``-1`` is unlimited (measured on the owner's project, design §2 rule 15).
    """
    values = {}
    for info in body.get("dimensionsInfos", []):
        base_model = (info.get("dimensions") or {}).get("base_model")
        if base_model:
            values[base_model] = int((info.get("details") or {}).get("value", 0))
    return values


def _model_names(body: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (entry["name"].rsplit("/", 1)[-1], entry.get("versionId") or "")
        for entry in body.get("publisherModels", [])
    ]


def gemini_names(body: dict[str, Any]) -> list[str]:
    """The Gemini chat models in Model Garden's ``google`` listing."""
    return [
        name
        for name, _version in _model_names(body)
        if name.startswith("gemini-") and not any(word in name for word in _NOT_CHAT)
    ]


#: Whether a model is served ``(at the provider's location, at global)``; ``None``
#: where it could not be told. Global is only asked about a model missing locally.
Served = tuple[bool | None, bool | None]


def vertex_gemini_models(
    body: dict[str, Any], served: dict[str, Served] | None = None, location: str = ""
) -> list[DiscoveredModel]:
    """Gemini models, each judged by whether *location* serves it.

    Model Garden lists models without saying where they are served; *served*
    comes from asking each location (:func:`_served`).
    """
    models = []
    for name in gemini_names(body):
        state, note = _gemini_availability((served or {}).get(name), location)
        models.append(DiscoveredModel(id=name, availability=state, note=note))
    return models


def _gemini_availability(served: Served | None, location: str) -> tuple[Availability, str]:
    if served is None or served[0] is None:
        return Availability.UNKNOWN, ""
    here, at_global = served
    if here:
        return Availability.AVAILABLE, ""
    if at_global:
        return Availability.NOT_IN_REGION, (
            f"not served in {location}; it is at global. Give it its own location in Settings → Models"
        )
    return Availability.NOT_IN_REGION, f"not served in {location}" + (
        "" if location == "global" else " or at global"
    )


def _serves(headers: dict[str, str], project: str, location: str, model: str) -> bool | None:
    """Whether *location* serves *model*: a free ``countTokens`` call, 200 or 404."""
    host = vertex_host(location)
    url = _COUNT_URL.format(host=host, project=project, location=location, model=model)
    try:
        response = httpx.post(url, headers=headers, json=_PROBE, timeout=LISTING_TIMEOUT_SECONDS)
    except httpx.HTTPError:
        return None
    return {200: True, 404: False}.get(response.status_code)


def _served(
    headers: dict[str, str], project: str, location: str, names: list[str]
) -> dict[str, Served]:
    """Where each of *names* is served: at *location*, and at global for the ones it lacks."""
    with ThreadPoolExecutor(max_workers=_LISTING_WORKERS) as pool:
        here = dict(
            zip(
                names,
                pool.map(lambda n: _serves(headers, project, location, n), names),
                strict=True,
            )
        )
        missing = [n for n, ok in here.items() if ok is False and location != "global"]
        at_global = dict(
            zip(
                missing,
                pool.map(lambda n: _serves(headers, project, "global", n), missing),
                strict=True,
            )
        )
    return {name: (here[name], at_global.get(name)) for name in names}


def vertex_claude_models(
    body: dict[str, Any], quotas: dict[str, int] | None
) -> list[DiscoveredModel]:
    """Claude models on Vertex, each judged by this project's quota for it."""
    models = []
    for name, version in _model_names(body):
        model_id = f"{name}@{version}" if version and version != "default" else name
        state, note = _claude_availability(name, quotas)
        models.append(DiscoveredModel(id=model_id, tools=True, availability=state, note=note))
    return models


def _claude_availability(name: str, quotas: dict[str, int] | None) -> tuple[Availability, str]:
    if quotas is None:
        return (
            Availability.UNKNOWN,
            "enable the Cloud Quotas API to see whether your quota allows it",
        )
    quota = quotas.get(f"anthropic-{name}")
    if quota is None:
        return Availability.UNKNOWN, ""
    if quota == 0:
        return Availability.NEEDS_QUOTA, (
            f"your quota for it is 0 — request an increase under IAM & Admin → Quotas, "
            f"filter base_model:anthropic-{name}, location global"
        )
    return Availability.AVAILABLE, "if a call is refused, enable it in Model Garden"


def vertex_open_models(publisher: str, body: dict[str, Any]) -> list[DiscoveredModel]:
    """*publisher*'s models served as a service on Vertex, as ``publisher/name-maas`` ids."""
    return [
        DiscoveredModel(
            id=f"{publisher}/{name}",
            availability=Availability.UNKNOWN,
            note="available once enabled in Model Garden",
        )
        for name, _version in _model_names(body)
        if name.endswith("-maas")
    ]


__all__ = [
    "MAAS_PUBLISHERS",
    "MULTI_REGIONS",
    "VertexProvider",
    "google_credentials",
    "maas_endpoint",
    "quota_values",
    "vertex_host",
    "vertex_claude_models",
    "gemini_names",
    "vertex_gemini_models",
    "vertex_open_models",
]
