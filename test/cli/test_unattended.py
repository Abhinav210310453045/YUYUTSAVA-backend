"""A run with nobody at the terminal: a script, a cron job, a benchmark.

With no stdin every question used to be a silent no: the run went on, and finished
without having run a single command. What ``--no-permission-check`` then allows is in
``test/permissions/test_attacks.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import unittest
from typing import Any
from unittest import mock

from test.support.permissions import a_question
from yuyutsava.cli.render.terminal_stream import prompt_permission


class NobodyAtTheTerminal(unittest.TestCase):
    def _asked(self, payload: Any, typed: str = "") -> str:
        with (
            mock.patch("sys.stdin", io.StringIO(typed)),
            contextlib.redirect_stderr(io.StringIO()) as said,
            contextlib.redirect_stdout(io.StringIO()) as answered,
        ):
            answer = asyncio.run(prompt_permission(payload))
        self.assertEqual(answered.getvalue(), "")  # a script reads the answer there
        self.said = said.getvalue()
        return answer

    def test_a_permission_is_refused_and_the_run_goes_on(self) -> None:
        self.assertEqual(self._asked(a_question()), "reject")
        self.assertIn("--no-permission-check", self.said)

    def test_a_question_is_answered_so_the_agent_can_decide(self) -> None:
        one = {"question": "Which port?", "header": "Port"}
        two = {"question": "Which host?", "header": "Host"}
        single = {"type": "user_question", "question": "Which port?", "questions": [one]}
        self.assertIn("best judgement", self._asked(single))
        both = self._asked({**single, "questions": [one, two]})
        self.assertRegex(both, r"^Port: Nobody .*\nHost: Nobody ")

    def test_someone_there_is_still_asked(self) -> None:
        self.assertEqual(self._asked(a_question(), "y\n"), "approve")
        self.assertEqual(self._asked(a_question(), "s\n"), "approve_session")
        self.assertEqual(self._asked(a_question(), "\n"), "reject")
        self.assertNotIn("--no-permission-check", self.said)


if __name__ == "__main__":
    unittest.main()
