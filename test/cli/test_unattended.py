"""A run with nobody at the terminal: a script, a cron job, a benchmark.

``--no-permission-check`` covered only deepagents' ``execute``, which the model never
sees. Every ``tr_execute`` still asked, and with no stdin that was a silent no: the run
went on, and finished without having run a single command.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from yuyutsava.agents.task_runner import agent as agent_mod
from yuyutsava.agents.task_runner.agent import TaskRunnerAgent
from yuyutsava.agents.task_runner.permissions import build_interrupt_payload
from yuyutsava.cli.render.terminal_stream import prompt_permission
from yuyutsava.core.agent_stack import gateway_policy
from yuyutsava.core.deps import StackWiring
from yuyutsava.models.operations import FilesystemZone, OperationRequest, OperationType


def _request(operation: OperationType, path: str, **context: Any) -> OperationRequest:
    return OperationRequest(
        request_id="r1",
        task_id="t1",
        task_description="test",
        operation=operation,
        paths=[path],
        reason="because",
        additional_context=context,
    )


COMMAND = _request(OperationType.EXECUTE, "/host", command="true", timeout=10)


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
        gateway = build_interrupt_payload(COMMAND, FilesystemZone.EXTERNAL).to_interrupt_dict()
        raw = {"type": "permission_request", "command": "rm -rf x", "reason": "deletes"}
        for payload in (gateway, raw):
            with self.subTest(payload["type"]):
                self.assertEqual(self._asked(payload), "reject")
                self.assertIn("--no-permission-check", self.said)

    def test_a_question_is_answered_so_the_agent_can_decide(self) -> None:
        one = {"question": "Which port?", "header": "Port"}
        two = {"question": "Which host?", "header": "Host"}
        single = {"type": "user_question", "question": "Which port?", "questions": [one]}
        self.assertIn("best judgement", self._asked(single))
        both = self._asked({**single, "questions": [one, two]})
        self.assertRegex(both, r"^Port: Nobody .*\nHost: Nobody ")

    def test_someone_there_is_still_asked(self) -> None:
        gateway = build_interrupt_payload(COMMAND, FilesystemZone.EXTERNAL).to_interrupt_dict()
        self.assertEqual(self._asked(gateway, "y\n"), "approve")
        self.assertEqual(self._asked(gateway, "\n"), "reject")
        self.assertNotIn("--no-permission-check", self.said)


class WithNoPermissionCheck(unittest.TestCase):
    def setUp(self) -> None:
        for name in ("ws", "outside"):
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            setattr(self, name, Path(folder.name).resolve())

    def _handle(self, request: OperationRequest, *, permission_check: bool):
        policy = gateway_policy(StackWiring(), permission_check=permission_check)
        agent = TaskRunnerAgent(self.ws, policy=policy)
        with mock.patch.object(agent_mod, "interrupt", return_value="reject") as asked:
            answer = asyncio.run(agent.handle(request))
        return answer.status, asked.called

    def test_nothing_it_covers_asks(self) -> None:
        inside, outside = self.ws / "a.txt", self.outside / "b.txt"
        inside.write_text("a")
        outside.write_text("b")
        for request in (
            COMMAND,
            _request(OperationType.READ, str(outside)),
            _request(OperationType.DELETE, str(inside)),
        ):
            with self.subTest(request.operation.value):
                self.assertEqual(self._handle(request, permission_check=True), ("denied", True))
                self.assertEqual(self._handle(request, permission_check=False), ("success", False))

    def test_system_files_and_admin_commands_are_not_covered(self) -> None:
        system = _request(OperationType.READ, "/etc/passwd")
        self.assertEqual(self._handle(system, permission_check=False), ("denied", False))
        admin = _request(OperationType.EXECUTE, "/host", command="true", elevated=True)
        self.assertEqual(self._handle(admin, permission_check=False), ("denied", True))

    def test_the_daemons_own_policy_is_kept(self) -> None:
        mine = object()
        for checking in (True, False):
            wiring = StackWiring(policy=mine)
            self.assertIs(gateway_policy(wiring, permission_check=checking), mine)


if __name__ == "__main__":
    unittest.main()
