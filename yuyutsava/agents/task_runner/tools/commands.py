"""TaskRunner tools: reading, typing into and stopping commands in the background.

Only for an agent whose chat can have them. They are started by the ``tr_execute``
family with ``background``.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import BaseTool, tool

from yuyutsava.agents.task_runner.commands import Command
from yuyutsava.agents.task_runner.tools.support import ToolContext
from yuyutsava.run_context import thread_id_from_runtime

#: What one look gives back. The rest is one ``everything`` away.
_ONE_LOOK = 16_000
_LONGEST_WAIT = 60


def make_command_tools(ctx: ToolContext) -> list[BaseTool]:
    """Build the tools for commands that go on in the background."""
    agent = ctx.agent

    def _find(number: int) -> Command | None:
        return agent.commands.find(thread_id_from_runtime(default=""), number)

    def _unknown(number: int) -> str:
        there = agent.commands.of(thread_id_from_runtime(default=""))
        listed = "; ".join(f"{c.number}: {c.text[:80]} ({c.state})" for c in there)
        return _answer("error", error=f"There is no command {number}. There is: {listed or 'none'}")

    @tool
    async def tr_command_output(
        number: int, wait: int = 0, until: str = "", everything: bool = False
    ) -> str:
        """Read what a command in the background wrote since you last looked.

        Returns JSON {status, state, exit_code, output}. state is running, ended or
        stopped. Do not poll: you are told by yourself when a command ends. Look when
        you need something now, like whether a server is ready or what a program asks.

        Args:
            number: The command's number, from when it was started.
            wait: Seconds to wait for something new (at most 60).
            until: With wait: until this text appears, e.g. "ready on".
            everything: All of the output from the start, not only what is new.
        """
        command = _find(number)
        if command is None:
            return _unknown(number)
        if wait > 0 and not everything:
            await agent.commands.wait(command, min(wait, _LONGEST_WAIT), until)
        return _answer("success", **_look(command, everything=everything))

    @tool
    async def tr_command_input(number: int, text: str, reason: str, enter: bool = True) -> str:
        """Type a line into a command in the background, to answer what it asks.

        For a command outside the sandbox the user is asked every time. Never type a
        password, a key or a code: tell the user to run that command themselves. It
        cannot steer programs that draw a whole screen or a menu for the arrow keys.
        Read the answer with tr_command_output(number, wait=5).

        Args:
            number: The command's number.
            text: What to type.
            reason: Why (shown to the user when they are asked).
            enter: Press Enter after it.
        """
        refused = await agent.refusal(
            "tr_command_input",
            {"number": number, "text": text, "reason": reason, "enter": enter},
            ctx.agent_name,
        )
        if refused:
            return _answer("denied", error=refused)
        command = _find(number)
        if command is None:
            return _unknown(number)
        if not await agent.commands.type(command, text + ("\n" if enter else "")):
            return _answer("error", error=f"Command {number} does not read any more.")
        return _answer("success", typed=text)

    @tool
    async def tr_command_stop(number: int) -> str:
        """Stop a command in the background, and everything it started.

        Args:
            number: The command's number.
        """
        command = _find(number)
        if command is None:
            return _unknown(number)
        if not await agent.commands.stop(command):
            return _answer("success", state=command.state, exit_code=command.exit_code)
        return _answer("success", state="stopped")

    return [tr_command_output, tr_command_input, tr_command_stop]


def _look(command: Command, *, everything: bool) -> dict[str, Any]:
    """How *command* stands, and what it wrote since the last look, or all of it."""
    text, end, missing = command.output.read(0 if everything else command.seen)
    command.seen = end
    said: dict[str, Any] = {"state": command.state, "exit_code": command.exit_code}
    if not everything and len(text) > _ONE_LOOK:
        text, missing = text[-_ONE_LOOK:], True
    if missing:
        said["note"] = (
            "The oldest output was dropped, there was too much."
            if everything
            else "Only the end of what is new. everything=true gives all of it."
        )
    if command.over.is_set() and command.note:
        text = f"{text}\n{command.note}"
    return {**said, "output": text.strip("\n")}


def _answer(status: str, **more: Any) -> str:
    return json.dumps({"status": status, **more}, ensure_ascii=False)
