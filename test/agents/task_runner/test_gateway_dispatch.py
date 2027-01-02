"""What each tr_* tool runs once it is allowed, and with what.

Driven through the real tools with a person who says yes, a stand-in exec backend
and a stand-in host shell: the arguments on the way in, the call on the way out.

Run:  .venv/bin/python -m pytest test/agents/task_runner/test_gateway_dispatch.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from test.support.permissions import PermissionCase
from yuyutsava.agents.task_runner import executor
from yuyutsava.permissions import Permit

RAW = {"stdout": "out", "stderr": "err", "exit_code": 3}


class _Backend:
    sandboxed = True

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def run(self, command: str, cwd: Path, timeout: int, permit: Permit) -> dict:
        self.calls.append(("run", command, cwd, timeout, permit.run.hosts))
        return RAW

    async def run_python(self, script: Path, cwd: Path, timeout: int, permit: Permit) -> dict:
        self.calls.append(("run_python", script, cwd, timeout, permit.run.hosts))
        return RAW


class DispatchCase(PermissionCase):
    sandbox = True

    def setUp(self) -> None:
        super().setUp()
        self.person.answer = "approve"
        self.backend = self.runner.exec_backend = _Backend()
        self.host_runs: list[tuple] = []

        async def _host(command, cwd, timeout, *, elevated=False):
            self.host_runs.append((command, cwd, timeout, elevated))
            return RAW

        patch = mock.patch.object(executor, "execute_run", _host)
        patch.start()
        self.addCleanup(patch.stop)

    def ok(self, tool: str, **args):
        answer = self.call(tool, **args)
        self.assertEqual(answer["status"], "success", answer)
        return answer["result"]


class Files(DispatchCase):
    def test_write_append_then_read_a_window(self) -> None:
        self.ok("tr_write_file", path="a.txt", content="1\n2\n")
        self.ok("tr_write_file", path="a.txt", content="3\n4\n", append=True)
        res = self.ok("tr_read_file", path="a.txt", offset=1, limit=2)
        window = tuple(res[k] for k in ("offset", "limit", "returned_lines", "total_lines"))
        self.assertEqual(window, (1, 2, 2, 4))
        self.assertTrue(res["has_more"])
        self.assertIsNotNone(res["truncation_notice"])
        self.assertIn("2", res["content"])

    def test_a_whole_read_has_no_notice(self) -> None:
        (self.project / "b.txt").write_text("only\n")
        res = self.ok("tr_read_file", path="b.txt")
        self.assertFalse(res["has_more"])
        self.assertIsNone(res["truncation_notice"])

    def test_list_and_glob(self) -> None:
        for n in ("x.py", "y.py", "z.txt"):
            (self.project / n).write_text("")
        listed = self.ok("tr_ls", path=".", max_entries=2)
        self.assertEqual((listed["returned"], listed["root"]), (2, str(self.project)))
        self.assertTrue(listed["has_more"])
        found = self.ok("tr_glob", path=".", pattern="*.py")
        self.assertEqual(sorted(e["name"] for e in found["entries"]), ["x.py", "y.py"])

    @unittest.skipIf(sys.platform == "win32", "needs symlinks")
    def test_deleting_a_link_leaves_what_it_leads_to(self) -> None:
        (self.project / "link").symlink_to(self.private)
        self.ok("tr_delete_file", path="link")
        self.assertFalse((self.project / "link").is_symlink())
        self.assertTrue(self.secret.exists())


class Execute(DispatchCase):
    def test_a_grep_runs_in_python(self) -> None:
        (self.project / "g.txt").write_text("alpha\nneedle here\n")
        self.assertIn("needle here", self.ok("tr_grep", path=".", pattern="needle")["stdout"])
        self.assertEqual(self.backend.calls + self.host_runs, [])

    def test_a_python_script_goes_to_the_backend_with_sandbox_cwd(self) -> None:
        script = self.project / "s.py"
        script.write_text("print(1)")
        res = self.ok("tr_run_python", script_path="s.py")
        self.assertEqual((res["stdout"], res["exit_code"]), ("out", 3))
        sandbox = self.runner.sandbox_root
        self.assertEqual(self.backend.calls, [("run_python", script, sandbox, 120, ())])

    def test_a_sandboxed_command_goes_to_the_backend(self) -> None:
        self.ok("tr_execute_in_sandbox", command="ls", timeout=7, hosts=["x.org"])
        sandbox = self.runner.sandbox_root
        self.assertEqual(self.backend.calls, [("run", "ls", sandbox, 7, ("x.org",))])
        self.assertEqual(self.host_runs, [])

    def test_a_plain_or_admin_command_runs_on_the_host(self) -> None:
        self.ok("tr_execute", command="echo hi", timeout=9)
        self.ok("tr_execute", command="id", elevated=True)
        self.assertEqual(
            self.host_runs,
            [("echo hi", self.project, 9, False), ("id", self.project, 120, True)],
        )
        self.assertEqual(self.backend.calls, [])


if __name__ == "__main__":
    unittest.main()
