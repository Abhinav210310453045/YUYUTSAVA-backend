"""The only way out of the sandbox: an HTTP proxy that knows which websites are allowed.

A command has no network of its own. Its programs find this proxy through the usual
``HTTPS_PROXY`` variables, and it connects them to the hosts the user allowed for
that command and to nothing else. What it refuses it remembers, so the agent can
be told which website was missing instead of "could not resolve host".

It checks names, and then the address behind a name: a website that points its name
at this computer or the local network is refused, unless the user allowed that
address itself.

One proxy per command, on a port of its own, and a password only that command has.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ipaddress
import logging
import secrets
import socket
from urllib.parse import urlsplit

from yuyutsava.permissions.rules import host_matches
from yuyutsava.sandbox.spec import own_ports

logger = logging.getLogger("yuyutsava.sandbox.proxy")

_MAX_HEAD = 64 * 1024
_CONNECT_TIMEOUT = 20.0


def _is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


async def _public_addresses(host: str, port: int) -> list[str]:
    """Where *host* is, without any address on this computer or its network."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    found = dict.fromkeys(str(info[4][0]).split("%")[0] for info in infos)
    return [a for a in found if ipaddress.ip_address(a).is_global]


class WebGate:
    """Use as ``async with WebGate(hosts) as gate``; then ``gate.env()``."""

    def __init__(self, hosts: tuple[str, ...]) -> None:
        self._hosts = hosts
        self._password = secrets.token_urlsafe(24)
        self._server: asyncio.Server | None = None
        self._open: set[asyncio.Task[None]] = set()
        #: Hosts something asked for and did not get, in order.
        self.refused: list[str] = []
        self.port = 0

    async def __aenter__(self) -> WebGate:
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_: object) -> None:
        assert self._server is not None  # noqa: S101 — set in __aenter__
        self._server.close()
        for task in self._open:
            task.cancel()
        await asyncio.gather(*self._open, return_exceptions=True)

    def env(self, port: int | None = None) -> dict[str, str]:
        """The variables programs look for. *port* when a relay stands in between."""
        url = f"http://yuyutsava:{self._password}@127.0.0.1:{port or self.port}"
        names = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
        both = {n: url for name in names for n in (name, name.lower())}
        local = "localhost,127.0.0.1,::1"
        return {**both, "NO_PROXY": local, "no_proxy": local}

    # -- one connection ----------------------------------------------------

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None  # noqa: S101 — a server callback runs in one
        self._open.add(task)
        try:
            await self.serve(reader, writer)
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            logger.debug("web gate: connection dropped", exc_info=True)
        finally:
            self._open.discard(task)
            with contextlib.suppress(Exception):
                writer.close()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One client: read what it wants, decide, connect, and pass bytes both ways."""
        head = await reader.readuntil(b"\r\n\r\n")
        if len(head) > _MAX_HEAD:
            raise ValueError("request head too long")
        first, *lines = head.decode("latin-1").split("\r\n")
        method, target, version = first.split(" ", 2)
        headers = [line.partition(":") for line in lines if line]
        if not self._knows(headers):
            await _answer(writer, "407 Proxy Authentication Required", "no password")
            return
        if method.upper() == "CONNECT":
            host, port = _host_port(f"//{target}", 443)
            upstream = await self._connect(host, port, writer)
            if upstream is None:
                return
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            parts = urlsplit(target)
            host, port = _host_port(target, 80)
            if parts.scheme != "http" or not host:
                await _answer(writer, "400 Bad Request", "only http and https addresses")
                return
            upstream = await self._connect(host, port, writer)
            if upstream is None:
                return
            path = parts._replace(scheme="", netloc="").geturl() or "/"
            kept = [
                f"{name}:{value}"
                for name, _, value in headers
                if not name.lower().startswith("proxy-") and name.lower() != "connection"
            ]
            request = "\r\n".join([f"{method} {path} {version}", *kept, "Connection: close"])
            upstream[1].write(f"{request}\r\n\r\n".encode("latin-1"))
        await writer.drain()
        await _both_ways((reader, writer), upstream)

    def _knows(self, headers: list[tuple[str, str, str]]) -> bool:
        expected = base64.b64encode(f"yuyutsava:{self._password}".encode()).decode()
        said = next((v for n, _, v in headers if n.lower() == "proxy-authorization"), "")
        scheme, _, value = said.strip().partition(" ")
        return scheme.lower() == "basic" and secrets.compare_digest(value.strip(), expected)

    async def _connect(
        self, host: str, port: int, writer: asyncio.StreamWriter
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | None:
        """A connection to an allowed host, or ``None`` after saying why not."""
        if not any(host_matches(rule, host) for rule in self._hosts):
            if host not in self.refused:
                self.refused.append(host)
            await _answer(writer, "403 Forbidden", f"{host} is not allowed for this command")
            return None
        if _is_address(host) and not ipaddress.ip_address(host).is_global:
            if port in await asyncio.to_thread(own_ports):
                await _answer(writer, "403 Forbidden", "that is YUYUTSAVA itself")
                return None
        try:
            # Any other address the user allowed is what they meant, wherever it is.
            addresses = [host] if _is_address(host) else await _public_addresses(host, port)
            if not addresses:
                await _answer(writer, "403 Forbidden", f"{host} is not on the internet")
                return None
            for address in addresses:
                with contextlib.suppress(OSError, asyncio.TimeoutError):
                    return await asyncio.wait_for(
                        asyncio.open_connection(address, port), _CONNECT_TIMEOUT
                    )
        except OSError:
            pass
        await _answer(writer, "502 Bad Gateway", f"{host} could not be reached")
        return None


def _host_port(url: str, default: int) -> tuple[str, int]:
    parts = urlsplit(url)
    return (parts.hostname or "").lower(), parts.port or default


async def _answer(writer: asyncio.StreamWriter, status: str, why: str) -> None:
    body = f"YUYUTSAVA sandbox: {why}\n"
    auth = 'Proxy-Authenticate: Basic realm="sandbox"\r\n' if status.startswith("407") else ""
    writer.write(
        f"HTTP/1.1 {status}\r\n{auth}Content-Type: text/plain\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n{body}".encode()
    )
    await writer.drain()


Pair = tuple[asyncio.StreamReader, asyncio.StreamWriter]


async def _both_ways(a: Pair, b: Pair) -> None:
    async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError):
            while chunk := await reader.read(65536):
                writer.write(chunk)
                await writer.drain()
            if writer.can_write_eof():
                writer.write_eof()

    try:
        await asyncio.gather(_copy(a[0], b[1]), _copy(b[0], a[1]))
    finally:
        b[1].close()
