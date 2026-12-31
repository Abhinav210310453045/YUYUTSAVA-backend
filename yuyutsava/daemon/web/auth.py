"""Who may talk to the daemon API: this computer's own programs, or a token.

Two questions, asked of every request and of every WebSocket:

1. **Did a web page the user happens to have open send this?** A browser lets
   any page open a WebSocket to ``127.0.0.1`` and send it plain form posts, so
   "it came from this computer" proves nothing by itself. The ``Origin`` header
   does: a browser always sets it and a page cannot change it. A foreign one is
   refused (:func:`origin_allowed`). So is a ``Host`` that is not a name for this
   computer: a site can point its own name at ``127.0.0.1`` and then counts as
   the *same* origin (:func:`is_local_name`).
2. **Does the caller need the token?** Below.

Threat model, per the master plan: Tailscale ACLs are the outer wall — this
token is defense-in-depth inside the tailnet. Loopback binds stay
unauthenticated so the Electron renderer is untouched.

Rules:

- Loopback bind (``127.*`` / ``localhost`` / ``::1``): auth is NOT enforced.
- Non-loopback bind: every request and WebSocket needs ``Authorization: Bearer
  <token>``, compared constant-time. ``GET /health`` stays open as the
  reachability probe. ``?token=`` is accepted ONLY on ``/stream`` and
  ``/ws/converse``, whose browser clients cannot set headers (acceptable
  in-tailnet; never logged — the HTTP log middleware records the path without
  the query string).
- Behind a proxy on this computer (HTTPS, ``tailscale serve``) every caller
  arrives from ``127.0.0.1``. The name they used is listed in
  ``YUYUTSAVA_ALLOWED_HOSTS``, and they need the token.
- Token source: ``YUYUTSAVA_API_TOKEN`` env; when unset on a non-loopback
  bind, one is generated once into ``~/.yuyutsava/api_token`` (chmod 0600)
  and logged so the user can copy it to their phone.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, QueryParams
from starlette.types import ASGIApp, Receive, Scope, Send

from yuyutsava.storage.paths import state_dir

logger = logging.getLogger("yuyutsava.daemon.web.auth")

# Open even when auth is enforced: unauthenticated reachability probe
# (mobile app pings it to validate the server URL before asking for a token).
# Both the canonical /v1 path and the legacy alias are public.
_PUBLIC_PATHS = frozenset({"/health", "/v1/health"})

# The only paths where a query-string token is accepted (EventSource and
# WebSocket cannot set headers). /v1 canonical + legacy alias.
_QUERY_TOKEN_PATHS = frozenset({"/stream", "/v1/stream", "/ws/converse", "/v1/ws/converse"})

#: Pages that may call the API: the app's dev server and this daemon's own page.
LOCAL_ORIGINS = r"http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?"

#: The installed app's window. Only a file on this computer has this origin.
_APP_FILE_ORIGIN = "file://"

#: Set by a proxy: the caller is somewhere else, whatever address it came from.
_PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-real-ip")


def _listed(variable: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in os.environ.get(variable, "").split(",") if v.strip())


def allowed_origins() -> tuple[str, ...]:
    """``YUYUTSAVA_CORS_ORIGINS``: the pages allowed instead of the local ones."""
    return _listed("YUYUTSAVA_CORS_ORIGINS")


def allowed_hosts() -> frozenset[str]:
    """``YUYUTSAVA_ALLOWED_HOSTS``: the names a proxy on this computer answers to."""
    return frozenset(h.lower() for h in _listed("YUYUTSAVA_ALLOWED_HOSTS"))


def host_name(header: str) -> str:
    """The name in a ``Host`` header, without its port."""
    try:
        return (urlsplit(f"//{header.strip()}").hostname or "").lower()
    except ValueError:  # a malformed IPv6 address
        return ""


def is_local_name(name: str) -> bool:
    """Whether *name* can only mean a computer nearby, never a website's domain.

    An address, ``localhost``, or a name without a dot. A site that points its
    own domain at ``127.0.0.1`` still shows that domain here, and it has a dot.
    """
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return bool(name) and "." not in name


def origin_allowed(origin: str, host: str) -> bool:
    """Whether a page at *origin* may call the API at *host*.

    No origin means the caller is not a web page. The phone app sends the
    server's own address as its origin, which is what *host* is for; that is
    safe because *host* itself has been checked.
    """
    if not origin or origin == _APP_FILE_ORIGIN:
        return True
    listed = allowed_origins()
    if origin in listed or (not listed and re.fullmatch(LOCAL_ORIGINS, origin)):
        return True
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and parts.netloc.lower() == host.strip().lower()


def is_loopback_host(host: str) -> bool:
    """The bind-address test the app factory and AuthSettings share.

    Also matches the IPv4-mapped-IPv6 loopback form (``::ffff:127.0.0.1``)
    that can appear as a peer address on dual-stack sockets.
    """
    return host.startswith("127.") or host.startswith("::ffff:127.") or host in ("localhost", "::1")


def _load_or_generate_token() -> str:
    """Read ``~/.yuyutsava/api_token``; generate + persist (0600) if absent."""
    path = state_dir() / "api_token"
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    logger.warning(
        "auth: no YUYUTSAVA_API_TOKEN set for a non-loopback bind — generated "
        "one at %s. Clients must send 'Authorization: Bearer <token>'.",
        path,
    )
    return token


@dataclass(frozen=True)
class AuthSettings:
    """Resolved auth posture for one app instance."""

    token: str = ""
    enforce: bool = False  # True ⇔ bind host is non-loopback

    @classmethod
    def from_env(cls, *, host: str) -> "AuthSettings":
        enforce = not is_loopback_host(host)
        token = os.environ.get("YUYUTSAVA_API_TOKEN", "").strip()
        if (enforce or allowed_hosts()) and not token:
            token = _load_or_generate_token()
        return cls(token=token, enforce=enforce)


def check_request(
    settings: AuthSettings,
    *,
    path: str,
    authorization: str = "",
    query_token: str = "",
    peer_host: str = "",
    through_proxy: bool = False,
) -> bool:
    """Pure decision function the middleware (and tests) call.

    Returns True when the request may proceed.

    ``peer_host`` is the connecting client's address. When the bind is
    non-loopback (e.g. ``0.0.0.0`` for local UI + tailnet access), requests
    that still arrive over loopback are exempt — this keeps the Electron
    renderer untouched while tailnet peers continue to need the token. A
    loopback source cannot be spoofed from off-box. ``through_proxy`` withdraws
    that: the proxy is on this computer, its caller need not be.
    """
    if path in _PUBLIC_PATHS:
        return True
    if not through_proxy and (
        not settings.enforce or (peer_host and is_loopback_host(peer_host))
    ):
        return True
    supplied = ""
    if authorization.lower().startswith("bearer "):
        supplied = authorization[len("bearer ") :].strip()
    if not supplied and path in _QUERY_TOKEN_PATHS:
        supplied = query_token
    if not supplied or not settings.token:
        return False
    return secrets.compare_digest(supplied, settings.token)


def _refusal(settings: AuthSettings, scope: Scope) -> tuple[int, str, str] | None:
    """``(status, code, message)`` for a connection to turn away, else ``None``."""
    headers = Headers(scope=scope)
    client = scope.get("client")
    peer = client[0] if client else ""
    host = headers.get("host", "")
    name = host_name(host)
    known_proxy = name in allowed_hosts()
    if is_loopback_host(peer) and not known_proxy and not is_local_name(name):
        return (
            403,
            "unknown_host",
            f"{name or 'this name'} is not a name this daemon answers to. If it is yours, "
            "add it to YUYUTSAVA_ALLOWED_HOSTS.",
        )
    if not origin_allowed(headers.get("origin", ""), host):
        return 403, "foreign_page", "this page may not use the daemon"
    ok = check_request(
        settings,
        path=scope["path"],
        authorization=headers.get("authorization", ""),
        query_token=QueryParams(scope.get("query_string", b"")).get("token", ""),
        peer_host=peer,
        through_proxy=known_proxy or any(h in headers for h in _PROXY_HEADERS),
    )
    return None if ok else (401, "unauthorized", "missing or invalid bearer token")


class ConnectionGuard:
    """Ask :func:`_refusal` about every request and WebSocket before the app sees it.

    A plain ASGI middleware, not ``@app.middleware("http")``: that decorator
    never runs for a WebSocket, which is how the chat connection stayed open to
    any web page.
    """

    def __init__(self, app: ASGIApp, settings: AuthSettings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refusal = (
            _refusal(self.settings, scope) if scope["type"] in ("http", "websocket") else None
        )
        if refusal is None:
            await self.app(scope, receive, send)
            return
        status, code, message = refusal
        logger.warning("refused %s %s: %s", scope["type"], scope["path"], code)
        if scope["type"] == "websocket":
            # Closing before accepting is a 403 to the client.
            await receive()
            await send({"type": "websocket.close", "code": 1008, "reason": code})
            return
        response = JSONResponse(
            status_code=status, content={"code": code, "message": message, "details": {}}
        )
        await response(scope, receive, send)


def install_auth_middleware(app: FastAPI, settings: AuthSettings) -> None:
    """Put :class:`ConnectionGuard` in front of *app*.

    Must be installed BEFORE CORSMiddleware is added (Starlette wraps
    later-added middleware outside earlier ones), so CORS preflights —
    which carry no Authorization header — are answered by the CORS layer
    and never reach the 401.
    """
    app.add_middleware(ConnectionGuard, settings=settings)
