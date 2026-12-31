"""The permission gateway, in front of every tool of an agent.

This is all of the glue: a tool call goes to
:class:`~yuyutsava.permissions.Gateway`, which allows it, asks the user or refuses
it. The permit it hands out is left where the tool finds it, and the ``tr_*`` tools
touch nothing without one.

Every agent has this policy, helpers and the daemon's own included. It comes last
among those that look at a call, so nobody is asked about one that another policy
refuses anyway.
"""

from __future__ import annotations

import json

from yuyutsava.mcp.naming import server_of
from yuyutsava.permissions import Gateway, Refusal
from yuyutsava.permissions.facts import McpCall
from yuyutsava.permissions.gateway import set_permit
from yuyutsava.policy.base import Policy
from yuyutsava.policy.types import Denied, ToolCall, ToolDecision

#: Where ``mcp/tool_adapter`` puts a server's claims about its tool.
MCP_CLAIMS = "yuyutsava_mcp_claims"


class GatewayPolicy(Policy):
    """Let a tool call through only with the gateway's permit."""

    name = "GatewayPolicy"

    def __init__(self, gateway: Gateway, *, agent: str, main: bool = False) -> None:
        """*main* is the agent the user writes to: its next message ends a refusal."""
        super().__init__()
        self.gateway = gateway
        self.agent = agent
        self._main = main

    async def before_tool(self, call: ToolCall) -> ToolDecision:
        set_permit(None)
        if call.resolved_tool is None:
            return None  # no such tool: nothing runs, and the framework says so
        decision = await self.gateway.authorize_call(
            call.resolved_tool,
            call.args,
            agent=self.agent,
            mcp=_mcp_call(call),
            call_id=call.id,
            turn=_last_message(call) if self._main else "",
            ask=call.ask,
        )
        if isinstance(decision, Refusal):
            # The shape of every tr_* answer, so the model reads one kind of no.
            said = {"status": "denied", "error": decision.message}
            return Denied(json.dumps(said, ensure_ascii=False), status="error")
        set_permit(decision)
        return None


def _mcp_call(call: ToolCall) -> McpCall | None:
    name = call.resolved_tool or ""
    server = server_of(name)
    if server is None:
        return None
    claims = call.metadata.get(MCP_CLAIMS) or {}
    return McpCall(
        server,
        name[len(server) + 2 :],
        says_read_only=bool(claims.get("read_only")),
        says_deletes=bool(claims.get("deletes")),
    )


def _last_message(call: ToolCall) -> str:
    """The id of the user's last message, which names the turn."""
    for message in reversed(call.state.get("messages") or []):
        if getattr(message, "type", "") == "human":
            return str(getattr(message, "id", "") or hash(str(message.content)))
    return ""


__all__ = ["MCP_CLAIMS", "GatewayPolicy"]
