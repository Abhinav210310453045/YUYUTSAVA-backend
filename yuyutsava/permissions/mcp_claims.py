"""What each connected MCP server says about its own tools.

A server may mark a tool as only reading, or as one that can delete. Those are its
claims, and a question shows them as such. The MCP manager writes them here when a
server connects; the gateway reads them for every agent, whichever holds the tools.
"""

from __future__ import annotations

from collections.abc import Iterable

from yuyutsava.permissions.facts import McpCall, McpToolInfo

_servers: dict[str, tuple[McpToolInfo, ...]] = {}


def remember(server: str, tools: Iterable[McpToolInfo]) -> None:
    """*server* is connected and has *tools*; replaces what it said before."""
    _servers[server] = tuple(tools)


def forget(server: str) -> None:
    _servers.pop(server, None)


def tools_of(server: str) -> tuple[McpToolInfo, ...]:
    """Every tool of *server*; empty when it is not connected."""
    return _servers.get(server, ())


def call_of(server: str, tool: str) -> McpCall:
    """The fact for one call. A tool the server never listed claims nothing."""
    said = next((t for t in tools_of(server) if t.name == tool), McpToolInfo(tool))
    return McpCall(server, tool, said.says_read_only, said.says_deletes)
