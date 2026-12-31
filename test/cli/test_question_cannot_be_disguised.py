"""The one-shot terminal spells out hidden characters in a question.

The agent writes the reason. Printed as it came, a control code in it could move
the cursor up and rewrite the lines that say what is about to happen.

Run:  .venv/bin/python -m pytest test/cli/test_question_cannot_be_disguised.py
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import unittest
from unittest import mock

from yuyutsava.cli.render import terminal_stream

_EVIL = "tidy up\x1b[3A\x1b[2K\x9b1A\u202e\n  Risk      : LOW"


def _printed(payload: dict) -> str:
    out = io.StringIO()
    with (
        contextlib.redirect_stderr(out),
        mock.patch.object(terminal_stream, "_read", mock.AsyncMock(return_value="n")),
    ):
        asyncio.run(terminal_stream.prompt_permission(payload))
    return out.getvalue()


class QuestionCannotBeDisguised(unittest.TestCase):
    def test_a_file_question(self) -> None:
        text = _printed(
            {
                "type": "task_runner_permission",
                "operation": "delete",
                "paths": ["/home/u/\x1b[8mhidden"],
                "zone": "external",
                "reason": _EVIL,
                "requesting_agent": "main",
                "task_id": "t",
                "task_description": "",
                "risk_level": "HIGH",
            }
        )
        self._assert_plain(text)
        self.assertIn(r"/home/u/\x1b[8mhidden", text)

    def test_a_command_question(self) -> None:
        text = _printed({"type": "permission_request", "command": "ls\x1b[2K", "reason": _EVIL})
        self._assert_plain(text)
        self.assertIn(r"ls\x1b[2K", text)

    def _assert_plain(self, text: str) -> None:
        for bad in ("\x1b[3A", "\x1b[2K", "\x9b", "\u202e", "\x1b[8m"):
            self.assertNotIn(bad, text)
        self.assertIn(r"\x1b[3A", text)
        self.assertNotIn("\n  Risk      : LOW", text, "a line break made a line of its own")


if __name__ == "__main__":
    unittest.main()
