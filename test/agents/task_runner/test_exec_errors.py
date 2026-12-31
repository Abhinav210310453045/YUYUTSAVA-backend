"""A command or script that overruns its limit is one line and a usable message.

The executor documents a timeout as an expected outcome — "Raises
``asyncio.TimeoutError`` if the script exceeds *timeout* seconds" — and the
task runner returns it to the agent as an error. The R-ERR-01 sweep gave every
exec error a traceback, which made a user script that simply ran long print a
40-line stack at the end of a turn (found live), and the agent was told only
``"TimeoutError: "``. Anything else that escapes an operation is unexpected and
keeps its traceback.

Run:  .venv/bin/python -m pytest test/agents/task_runner/test_exec_errors.py
"""

from __future__ import annotations

import unittest
from pathlib import Path

from test.support.permissions import PermissionCase
from yuyutsava.permissions import Permit


class _Backend:
    sandboxed = True

    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def run_python(self, script: Path, cwd: Path, timeout: int, permit: Permit) -> dict:
        raise self._exc


class ExecErrors(PermissionCase):
    sandbox = True

    def _run(self, exc: BaseException) -> dict:
        (self.project / "s.py").write_text("print(1)")
        self.runner.exec_backend = _Backend(exc)
        return self.call("tr_run_python", script_path="s.py")

    def test_a_timeout_is_one_line_and_says_what_happened(self) -> None:
        with self.assertLogs("yuyutsava.task_runner", "WARNING") as logs:
            res = self._run(TimeoutError())
        self.assertEqual(res["status"], "error")
        self.assertIn("time limit", res["error"])
        timeouts = [r for r in logs.records if "EXEC TIMEOUT" in r.getMessage()]
        self.assertEqual(len(timeouts), 1)
        self.assertIsNone(timeouts[0].exc_info, "a timeout printed a traceback")

    def test_anything_else_keeps_its_traceback(self) -> None:
        with self.assertLogs("yuyutsava.task_runner", "ERROR") as logs:
            res = self._run(RuntimeError("boom"))
        self.assertEqual(res["status"], "error")
        self.assertIn("RuntimeError: boom", res["error"])
        self.assertIsNotNone(logs.records[0].exc_info)


if __name__ == "__main__":
    unittest.main()
