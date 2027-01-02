"""What the daemon wants to know, asked in a terminal chat as well as in the app.

A running daemon has work of its own in the background, and a question from it can be
answered here or in the desktop app: the chat follows the daemon's events and answers over
its API, so both stay in step. The chat's own background tasks are a different thing, on
a host of the chat's own: :mod:`yuyutsava.cli.background`.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any

from yuyutsava.cli.async_hitl import CliRemoteHitl
from yuyutsava.cli.remote_attach import CliAttachClient
from yuyutsava.daemon.singleton import read_daemon_discovery


def loopback_url(url: str) -> str:
    """Rewrite a daemon web URL to loopback so the CLI is auth-exempt.

    The daemon may advertise a non-loopback bind (e.g. ``http://0.0.0.0:7654``)
    with bearer auth enforced; connecting from 127.0.0.1 is exempt.
    """
    return url.replace("://0.0.0.0", "://127.0.0.1").replace("://[::]", "://127.0.0.1")


@dataclass
class BackgroundApprovals:
    """The daemon's questions, for as long as the chat is open."""

    remote: Any | None = None

    @classmethod
    async def open(cls) -> BackgroundApprovals:
        disco = read_daemon_discovery()
        daemon_web = disco.get("web_url") if isinstance(disco, dict) else None
        if not daemon_web:
            return cls()
        remote = CliRemoteHitl(
            CliAttachClient(base_url=loopback_url(str(daemon_web)), label="yuyutsava-chat")
        )
        await remote.start()
        return cls(remote=remote)

    async def aclose(self) -> None:
        if self.remote is not None:
            with contextlib.suppress(Exception):
                await self.remote.stop()


__all__ = ["BackgroundApprovals", "loopback_url"]
