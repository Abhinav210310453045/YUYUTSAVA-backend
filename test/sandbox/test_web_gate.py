"""The only way out of the sandbox lets a command reach what was allowed and no more.

Nothing here uses the internet: websites are servers of this test, found through a
fake name lookup.

Run:  .venv/bin/python -m pytest test/sandbox/test_web_gate.py
"""

from __future__ import annotations

import asyncio
import base64
import unittest
from unittest import mock
from urllib.parse import urlsplit

from yuyutsava.sandbox import proxy
from yuyutsava.sandbox.proxy import WebGate


class _Website:
    """Answers any request, and remembers what it was sent."""

    async def __aenter__(self) -> _Website:
        self.heard: list[str] = []
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_: object) -> None:
        self.server.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.heard.append((await reader.readuntil(b"\r\n\r\n")).decode())
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello")
        await writer.drain()
        writer.close()


async def _say(gate: WebGate, request: str, *, password: bool = True) -> str:
    """Send *request* to the gate and return everything it answered."""
    known = urlsplit(gate.env()["HTTPS_PROXY"])
    secret = base64.b64encode(f"{known.username}:{known.password}".encode()).decode()
    head = f"{request}\r\n" + (f"Proxy-Authorization: Basic {secret}\r\n" if password else "")
    reader, writer = await asyncio.open_connection("127.0.0.1", gate.port)
    writer.write(f"{head}\r\n".encode())
    if request.startswith("CONNECT"):
        writer.write(b"GET /inside HTTP/1.1\r\n\r\n")
    await writer.drain()
    try:
        return (await asyncio.wait_for(reader.read(), 5)).decode()
    finally:
        writer.close()


class TheWebGate(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.site = await self.enterAsyncContext(_Website())

    def _names_lead_here(self, public: bool = True) -> None:
        """Every name is this computer, and counts as being on the internet if *public*."""
        where = ["127.0.0.1"] if public else []
        patched = mock.patch.object(proxy, "_public_addresses", mock.AsyncMock(return_value=where))
        patched.start()
        self.addCleanup(patched.stop)

    async def test_an_allowed_website_is_reached(self) -> None:
        self._names_lead_here()
        async with WebGate(("good.example", "*.wide.example")) as gate:
            for request in (
                f"GET http://good.example:{self.site.port}/page HTTP/1.1",
                f"CONNECT good.example:{self.site.port} HTTP/1.1",
                f"CONNECT a.wide.example:{self.site.port} HTTP/1.1",
            ):
                self.assertIn("hello", await _say(gate, request), request)
            self.assertEqual(gate.refused, [])

    async def test_any_other_is_refused_and_named(self) -> None:
        self._names_lead_here()
        async with WebGate(("good.example",)) as gate:
            for host in ("evil.example", "good.example.evil.example", "xgood.example"):
                said = await _say(gate, f"CONNECT {host}:{self.site.port} HTTP/1.1")
                self.assertIn("403", said.splitlines()[0])
            self.assertEqual(len(gate.refused), 3)
        self.assertEqual(self.site.heard, [])

    async def test_an_allowed_name_cannot_lead_to_this_computer(self) -> None:
        found = [(2, 1, 6, "", (a, 0)) for a in ("127.0.0.1", "192.168.1.1", "169.254.169.254")]
        lookup = mock.AsyncMock(return_value=found)
        with mock.patch.object(asyncio.get_running_loop(), "getaddrinfo", lookup):
            async with WebGate(("good.example",)) as gate:
                said = await _say(gate, f"CONNECT good.example:{self.site.port} HTTP/1.1")
        self.assertIn("not on the internet", said)
        self.assertEqual(self.site.heard, [])

    async def test_an_address_is_reached_unless_it_is_this_program(self) -> None:
        request = f"GET http://127.0.0.1:{self.site.port}/ HTTP/1.1"
        async with WebGate(("127.0.0.1",)) as gate:
            self.assertIn("hello", await _say(gate, request))
            with mock.patch.object(proxy, "own_ports", return_value=(self.site.port,)):
                self.assertIn("YUYUTSAVA itself", await _say(gate, request))
        self.assertEqual(len(self.site.heard), 1)

    async def test_other_programs_cannot_use_it(self) -> None:
        self._names_lead_here()
        async with WebGate(("good.example",)) as gate:
            request = f"CONNECT good.example:{self.site.port} HTTP/1.1"
            self.assertIn("407", await _say(gate, request, password=False))
        self.assertEqual(self.site.heard, [])

    async def test_the_password_stays_here(self) -> None:
        self._names_lead_here()
        async with WebGate(("good.example",)) as gate:
            await _say(gate, f"GET http://good.example:{self.site.port}/ HTTP/1.1")
        self.assertNotIn("Proxy-Authorization", self.site.heard[0])


if __name__ == "__main__":
    unittest.main()
