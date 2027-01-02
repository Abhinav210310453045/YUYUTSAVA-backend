"""deepagents' own tools are hidden from the model, and refused if called anyway.

Hidden was not enough: a model can call a tool by a name it was never shown. The
raw ``execute`` then ran a command with no question in every helper agent and in
the daemon's own (GitHub issue 4).

Run:  .venv/bin/python -m pytest test/policy/test_hidden_tools_are_refused.py
"""

from __future__ import annotations

import asyncio
import unittest

from yuyutsava.policy.builtin.tool_filter import SUPPRESS_NAMES, ToolFilterPolicy
from yuyutsava.policy.types import Denied, ToolCall


def _decide(name: str, resolved: str | None = None):
    call = ToolCall(name=name, args={"command": "ls"}, resolved_tool=resolved)
    return asyncio.run(ToolFilterPolicy().before_tool(call))


class HiddenToolsAreRefused(unittest.TestCase):
    def test_every_hidden_builtin(self) -> None:
        self.assertIn("execute", SUPPRESS_NAMES)
        for name in SUPPRESS_NAMES:
            self.assertIsInstance(_decide(name, name), Denied, name)
            self.assertIsInstance(_decide("other", name), Denied, f"resolved to {name}")

    def test_our_own_tools_are_not(self) -> None:
        for name in ("tr_execute", "ctx_history", "write_todos", "task", "github__get_file"):
            self.assertIsNone(_decide(name, name), name)


if __name__ == "__main__":
    unittest.main()
