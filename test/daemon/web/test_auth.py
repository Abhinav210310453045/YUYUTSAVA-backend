"""Bearer auth: 401 without token, 200 with, loopback untouched.

Run:  .venv/bin/python -m pytest test/daemon/web/test_auth.py
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

import httpx
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from yuyutsava.daemon.web.app import create_app
from yuyutsava.daemon.web.app_deps import AppDeps
from yuyutsava.daemon.web.auth import AuthSettings, check_request
from yuyutsava.daemon.web.services.stream_service import WebHub


def _client(app, *, peer: str = "127.0.0.1") -> httpx.AsyncClient:
    # ``client`` sets request.client.host so tests can simulate a loopback
    # renderer vs an off-box (tailnet) peer.
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(peer, 12345)),
        base_url="http://test",
    )


def _app(host: str, auth: AuthSettings | None):
    return create_app(WebHub(store=object()), host=host, deps=AppDeps(auth=auth))


class CheckRequestTests(unittest.TestCase):
    """The pure decision function, including the /stream query-token rule."""

    settings = AuthSettings(token="sekret", enforce=True)

    def test_bearer_header_accepted(self) -> None:
        self.assertTrue(
            check_request(
                self.settings,
                path="/tasks",
                authorization="Bearer sekret",
            )
        )

    def test_missing_or_wrong_token_rejected(self) -> None:
        self.assertFalse(check_request(self.settings, path="/tasks"))
        self.assertFalse(
            check_request(
                self.settings,
                path="/tasks",
                authorization="Bearer wrong",
            )
        )

    def test_query_token_only_on_stream(self) -> None:
        self.assertTrue(
            check_request(
                self.settings,
                path="/stream",
                query_token="sekret",
            )
        )
        self.assertFalse(
            check_request(
                self.settings,
                path="/tasks",
                query_token="sekret",
            )
        )

    def test_health_is_public(self) -> None:
        self.assertTrue(check_request(self.settings, path="/health"))

    def test_not_enforced_passes_everything(self) -> None:
        relaxed = AuthSettings(token="", enforce=False)
        self.assertTrue(check_request(relaxed, path="/tasks"))

    def test_loopback_peer_exempt_when_enforced(self) -> None:
        # 0.0.0.0 bind enforces auth, but loopback peers (the Electron
        # renderer) are exempt without a token.
        for peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(
                check_request(
                    self.settings,
                    path="/tasks",
                    peer_host=peer,
                ),
                peer,
            )

    def test_non_loopback_peer_still_needs_token(self) -> None:
        self.assertFalse(
            check_request(
                self.settings,
                path="/tasks",
                peer_host="100.64.0.1",
            )
        )
        self.assertTrue(
            check_request(
                self.settings,
                path="/tasks",
                peer_host="100.64.0.1",
                authorization="Bearer sekret",
            )
        )


class AuthMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_non_loopback_requires_bearer(self) -> None:
        # /openapi.json: protected (not in the public set) yet stateless, so
        # the assertion exercises auth and nothing else.
        app = _app("100.64.0.1", AuthSettings(token="sekret", enforce=True))
        # Off-box peer: the loopback exemption does not apply.
        async with _client(app, peer="100.64.0.2") as client:
            r = await client.get("/openapi.json")
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.json()["code"], "unauthorized")

            r = await client.get(
                "/openapi.json",
                headers={"Authorization": "Bearer sekret"},
            )
            self.assertEqual(r.status_code, 200)

            # Reachability probe stays open.
            r = await client.get("/health")
            self.assertEqual(r.status_code, 200)

    async def test_loopback_peer_exempt_on_non_loopback_bind(self) -> None:
        # 0.0.0.0-style bind enforces auth, but the local renderer (loopback
        # peer) reaches protected routes without a token.
        app = _app("0.0.0.0", AuthSettings(token="sekret", enforce=True))
        async with _client(app, peer="127.0.0.1") as client:
            r = await client.get("/openapi.json")
            self.assertEqual(r.status_code, 200)

    async def test_loopback_needs_no_token(self) -> None:
        app = _app("127.0.0.1", AuthSettings(token="", enforce=False))
        async with _client(app) as client:
            r = await client.get("/health")
            self.assertEqual(r.status_code, 200)
            r = await client.get("/openapi.json")
            self.assertEqual(r.status_code, 200)

    def test_non_loopback_without_token_refused(self) -> None:
        with self.assertRaises(RuntimeError):
            _app("100.64.0.1", AuthSettings(token="", enforce=False))


_CHAT = "/ws/converse"


def _chat_opens(app, *, peer: str = "127.0.0.1", path: str = _CHAT, **headers: str) -> bool:
    """Whether a WebSocket to the chat is let in. Without a conversation manager
    an accepted one is then closed with 1013, "try again later"."""
    client = TestClient(app, base_url="http://127.0.0.1:7654", client=(peer, 1))
    try:
        with client.websocket_connect(path, headers=headers) as ws:
            ws.receive_text()
    except WebSocketDisconnect as closed:
        return closed.code == 1013
    raise AssertionError("the chat neither opened nor closed")


class WebPagesCannotUseTheDaemon(unittest.IsolatedAsyncioTestCase):
    """A page the user has open can reach 127.0.0.1. It must get nothing.

    The chat connection had no check at all: a page could start a chat, get the
    permission question it caused and answer "approve" itself.
    """

    def setUp(self) -> None:
        self.app = _app("127.0.0.1", AuthSettings())

    def test_the_chat_refuses_a_foreign_page(self) -> None:
        for origin in ("https://evil.example", "http://evil.localhost:8973", "null"):
            self.assertFalse(_chat_opens(self.app, origin=origin), origin)

    def test_the_chat_opens_for_the_app(self) -> None:
        for origin in ("http://localhost:5173", "http://127.0.0.1:7654", "file://"):
            self.assertTrue(_chat_opens(self.app, origin=origin), origin)
        self.assertTrue(_chat_opens(self.app), "a program, which sends no origin")

    def test_the_chat_refuses_a_site_that_points_its_name_here(self) -> None:
        self.assertFalse(
            _chat_opens(self.app, host="evil.example:7654", origin="http://evil.example:7654")
        )

    async def test_a_foreign_page_cannot_press_a_button(self) -> None:
        async with _client(self.app) as client:
            for path in ("/v1/system/reload", "/tasks/x/cancel"):
                r = await client.post(path, headers={"Origin": "https://evil.example"})
                self.assertEqual((r.status_code, r.json()["code"]), (403, "foreign_page"), path)

    async def test_an_unknown_name_is_refused(self) -> None:
        async with _client(self.app) as client:
            r = await client.get("/openapi.json", headers={"Host": "evil.example"})
            self.assertEqual((r.status_code, r.json()["code"]), (403, "unknown_host"))
            for host in ("localhost:7654", "127.0.0.1:7654", "[::1]:7654", "my-mac:7654"):
                r = await client.get("/openapi.json", headers={"Host": host})
                self.assertEqual(r.status_code, 200, host)


class TheChatNeedsTheTokenToo(unittest.TestCase):
    """The bearer check was HTTP middleware, which never runs for a WebSocket."""

    def setUp(self) -> None:
        self.app = _app("0.0.0.0", AuthSettings(token="sekret", enforce=True))

    def test_from_another_machine(self) -> None:
        self.assertFalse(_chat_opens(self.app, peer="100.64.0.2"))
        self.assertFalse(_chat_opens(self.app, peer="100.64.0.2", path=f"{_CHAT}?token=no"))
        # The phone app: the token in the address, the server's own address as origin.
        phone = {"host": "100.64.0.1:7654", "origin": "http://100.64.0.1:7654"}
        for path in (_CHAT, f"/v1{_CHAT}"):
            self.assertTrue(
                _chat_opens(self.app, peer="100.64.0.2", path=f"{path}?token=sekret", **phone)
            )

    def test_this_computer_needs_none(self) -> None:
        self.assertTrue(_chat_opens(self.app))


class BehindAProxyOnThisComputer(unittest.IsolatedAsyncioTestCase):
    """HTTPS in front makes everyone arrive from 127.0.0.1, which needed no token."""

    async def test_everyone_needs_the_token(self) -> None:
        app = _app("0.0.0.0", AuthSettings(token="sekret", enforce=True))
        named = {"Host": "yu.example.com"}
        forwarded = {"Host": "127.0.0.1:7654", "X-Forwarded-For": "203.0.113.9"}
        with mock.patch.dict(os.environ, {"YUYUTSAVA_ALLOWED_HOSTS": "yu.example.com"}):
            async with _client(app) as client:
                for headers in (named, forwarded):
                    r = await client.get("/openapi.json", headers=headers)
                    self.assertEqual(r.status_code, 401, headers)
                    headers = {**headers, "Authorization": "Bearer sekret"}
                    r = await client.get("/openapi.json", headers=headers)
                    self.assertEqual(r.status_code, 200, headers)


if __name__ == "__main__":
    unittest.main()
