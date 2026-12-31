"""Where the commands of agents run: kept from everything they were not allowed.

:mod:`~yuyutsava.sandbox.spec` says what one command may touch, from the permit the
gateway gave it. :mod:`~yuyutsava.sandbox.run` picks what this computer has to
enforce it: the Mac's own sandbox, bubblewrap with Landlock on Linux and in WSL2, or
Docker. See docs/architecture/decisions/ADR-007-permission-gateway.md.
"""

from __future__ import annotations

from yuyutsava.sandbox.run import ExecBackend, Sandbox, Status, status

__all__ = ["ExecBackend", "Sandbox", "Status", "status"]
