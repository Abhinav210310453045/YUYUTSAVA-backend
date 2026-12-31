"""A command in the background may do what was allowed when it started, and no more."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from typing import Any

from langchain_core.runnables.config import var_child_runnable_config

from test.support.permissions import PermissionCase, text_of
from yuyutsava.agents.task_runner.tools import bind_tools

#: PowerShell takes a quoted program for a text, unless it is called with &.
_CALL = "& " if os.name == "nt" else ""
ECHO = f'{_CALL}"{sys.executable}" -u -c "[print(\'got\', input()) for _ in range(9)]"'


class TypingAndStaying(PermissionCase):
    background = True

    def setUp(self) -> None:
        super().setUp()
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.addCleanup(self.stop_commands)

    def stop_commands(self) -> None:
        self.loop.run_until_complete(self.runner.commands.aclose())

    def call(self, tool: str, **args: Any) -> dict[str, Any]:
        """The same, with one loop for all calls: the commands go on between them."""
        run, asyncio.run = asyncio.run, self.loop.run_until_complete
        try:
            return super().call(tool, **args)
        finally:
            asyncio.run = run

    def started(self, tool: str = "tr_execute", **more: Any) -> int:
        self.person.answer = "approve"
        answer = self.call(tool, command=ECHO, background="job", **more)
        self.assertEqual(answer["status"], "success", answer)
        return answer["result"]["number"]

    def test_the_question_says_that_it_keeps_running(self) -> None:
        self.started()
        self.assertIn("Keeps running: in the background", text_of(self.person.asked[0]))

    def test_one_yes_to_a_shell_is_no_yes_to_what_is_typed_into_it(self) -> None:
        for answer in ("session", "project", "approve"):
            with self.subTest(answer):
                self.start()
                self.person.answer = answer
                shell = self.call("tr_execute", command=ECHO, background="job")["result"]["number"]
                self.questions()
                self.person.answer = "reject"
                typed = self.call("tr_command_input", number=shell, text="rm -rf ~")
                self.assertNotIn("typed", typed)
                asked = self.person.asked[0]
                self.assertIn("Text: rm -rf ~", text_of(asked))
                self.assertIn("Into: ", text_of(asked))
                self.assertEqual(
                    {c["answer"] for c in asked["choices"]},
                    {"approve", "reject"},
                    "nothing on offer that would be remembered",
                )
                seen = self.call("tr_command_output", number=shell, wait=1)
                self.assertNotIn("got", seen["output"])
                self.stop_commands()  # the next round starts afresh

    def test_a_command_allowed_for_the_chat_still_asks_when_it_is_typed(self) -> None:
        """A shell can hold another folder, other variables, or root by then."""
        self.person.answer = "session"
        self.call("tr_execute", command="echo hello")
        self.questions()
        self.call("tr_execute", command="echo hello")
        self.assertEqual(self.questions(), 0, "as a command of its own it is remembered")
        shell = self.started()
        self.questions()
        self.call("tr_command_input", number=shell, text="echo hello")
        self.assertEqual(self.questions(), 1)

    def test_every_line_asks_again(self) -> None:
        shell = self.started()
        self.questions()
        for text in ("one", "two"):
            self.assertEqual(
                self.call("tr_command_input", number=shell, text=text)["status"], "success"
            )
        self.assertEqual(self.questions(), 2)
        seen = self.call("tr_command_output", number=shell, wait=10, until="got two")
        self.assertIn("got one", seen["output"])

    def test_another_chat_does_not_reach_it(self) -> None:
        shell = self.started()
        self.questions()
        for tool, more in (
            ("tr_command_output", {}),
            ("tr_command_input", {"text": "x"}),
            ("tr_command_stop", {}),
        ):
            answer = self.call(tool, chat="chat-2", number=shell, **more)
            self.assertIn("There is no command", str(answer), tool)
        self.assertEqual(self.questions(), 0)
        self.assertEqual(self.call("tr_command_output", number=shell)["state"], "running")

    def test_a_chat_that_may_only_read_types_nothing(self) -> None:
        shell = self.started()
        os.environ["YUYUTSAVA_PERMISSIONS_LEVEL"] = "read_only"
        answer = self.call("tr_command_input", number=shell, text="x")
        self.assertNotIn("typed", answer)

    def test_not_as_administrator_and_not_for_a_subagent(self) -> None:
        self.person.answer = "approve"
        admin = self.call("tr_execute", command="ls", elevated=True, background="job")
        self.assertIn("administrator cannot go on in the background", admin["error"])
        helper = {t.name: t for t in bind_tools(self.runner, agent_name="helper")}
        self.assertNotIn("tr_command_input", helper)

        async def ask() -> str:
            var_child_runnable_config.set({"configurable": {"thread_id": "chat-1"}})
            self.gateway._ask = self.person
            return await helper["tr_execute"].ainvoke(
                {"command": "ls", "reason": "r", "background": "job"}
            )

        answer = json.loads(self.loop.run_until_complete(ask()))
        self.assertIn("only the main agent of an open chat", answer["error"])


class InThePretendSandbox(TypingAndStaying):
    """The same tools where commands are sandboxed: typing asks nothing there."""

    sandbox = True

    def test_typing_into_a_sandboxed_command_needs_no_question(self) -> None:
        self.person.answer = "reject"
        started = self.call("tr_execute_in_sandbox", command=ECHO, background="job")
        number = started["result"]["number"]
        self.assertEqual(
            self.call("tr_command_input", number=number, text="y")["status"], "success"
        )
        self.assertEqual(self.questions(), 0)
        self.assertIn(
            "got y", self.call("tr_command_output", number=number, wait=10, until="got y")["output"]
        )
        self.assertEqual(self.call("tr_command_stop", number=number)["state"], "stopped")
        self.assertEqual(self.call("tr_command_output", number=number)["state"], "stopped")


if __name__ == "__main__":
    unittest.main()
