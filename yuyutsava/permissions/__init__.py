"""One permission layer for every tool.

A tool call becomes plain facts (:mod:`~yuyutsava.permissions.describe`), each
fact is looked up in the zones (:mod:`~yuyutsava.permissions.zones`) and the
saved rules (:mod:`~yuyutsava.permissions.store`), and the gateway
(:mod:`~yuyutsava.permissions.gateway`) allows, asks or refuses. See
docs/architecture/decisions/ADR-007-permission-gateway.md.
"""

from __future__ import annotations

from yuyutsava.permissions.gateway import Gateway, NotPermitted, Permit, Refusal, current_permit

__all__ = ["Gateway", "NotPermitted", "Permit", "Refusal", "current_permit"]
