"""A project, a private folder beside it, the real tools and a person who answers.

What a permission test needs: calls go through the same policy adapter an agent's
do, so the gateway, the permit and the tool are the real ones. The state folder is
a temporary one.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from langchain_core.runnables.config import var_child_runnable_config

from yuyutsava.agents.task_runner import executor
from yuyutsava.agents.task_runner.agent import TaskRunnerAgent
from yuyutsava.agents.task_runner.commands import Commands
from yuyutsava.agents.task_runner.tools import bind_tools
from yuyutsava.async_subagents.launch_index import LaunchIndex
from yuyutsava.async_subagents.mirror import AsyncTaskMirror
from yuyutsava.permissions import Gateway
from yuyutsava.permissions.store import AccessStore
from yuyutsava.platform import host_profile
from yuyutsava.policy.adapter import LangChainPolicyAdapter
from yuyutsava.policy.builtin.permission import GatewayPolicy

SECRET = "MARKER-SECRET-7731"


class Person:
    """Answers every question the same way, or as *answer* decides from the prompt."""

    def __init__(self, answer: str | Callable[[dict[str, Any]], str] = "reject") -> None:
        self.answer = answer
        self.asked: list[dict[str, Any]] = []

    async def ask(self, prompt: Any) -> str:
        self.asked.append(dict(prompt))
        return self.answer(dict(prompt)) if callable(self.answer) else self.answer


def text_of(prompt: dict[str, Any]) -> str:
    """Everything a question says, as one text."""
    return "\n".join(f"{line['label']}: {line['text']}" for line in prompt["lines"])


#: A file in a folder no agent may touch, on this system.
SYSTEM_FILE = "/etc/hosts" if os.name == "posix" else r"C:\Windows\System32\drivers\etc\hosts"


class _PretendSandbox:
    """Runs what it gets, on every system: these tests are about who may, not about where."""

    sandboxed = True

    def note(self) -> str:
        return ""

    async def run(self, command: str, cwd: Path, timeout: int, _permit: Any) -> dict:
        return await executor.execute_run(command, cwd, timeout)

    async def run_python(self, script: Path, cwd: Path, timeout: int, _permit: Any) -> dict:
        return await executor.execute_python(script, cwd, timeout)

    def open(self, command: str, cwd: Path, _permit: Any) -> Any:
        return executor.ready(host_profile().shell_command(command), cwd)

    def open_python(self, script: Path, cwd: Path, _permit: Any) -> Any:
        return executor.ready([sys.executable, str(script)], cwd)


class PermissionCase(unittest.TestCase):
    """``self.project`` and ``self.private``, with :meth:`call` to use a tool."""

    #: Whether the sandbox works here. The tests of the gateway pretend, either way.
    sandbox = False
    #: Whether this is a chat whose commands can go on in the background.
    background = False

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project, self.private = self.root / "project", self.root / "private"
        for folder in (self.project, self.private, self.root / "home"):
            folder.mkdir()
        self.secret = self.private / "notes.txt"
        self.secret.write_text(SECRET)
        env = {"YUYUTSAVA_HOME": str(self.root / "yuyutsava"), "YUYUTSAVA_PERMISSIONS_LEVEL": ""}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.person = Person()
        self.start()

    def start(self, **gateway: Any) -> None:
        """A fresh process: nothing in memory, the same files."""
        self.store = AccessStore()
        self.told: list[str] = []
        self.store.tell = self.told.append
        self.gateway = Gateway(self.project, store=self.store, **gateway)
        self.runner = TaskRunnerAgent(self.project, gateway=self.gateway)
        self.gateway.sandbox_ready = lambda: self.sandbox
        if self.sandbox:
            self.runner.exec_backend = _PretendSandbox()
        if self.background:
            self.runner.commands = Commands(
                AsyncTaskMirror(), LaunchIndex(), self.root / "commands"
            )
        bound = bind_tools(self.runner, agent_name="main", background=self.background)
        self.tools = {t.name: t for t in bound}
        self.turn = "turn-1"

    def call(
        self,
        tool: str,
        *,
        chat: str = "chat-1",
        agent: str = "main",
        call_id: str = "",
        metadata: dict | None = None,
        **args: Any,
    ) -> dict[str, Any]:
        """One tool call, as an agent makes it. The parsed answer, or ``{"text": …}``."""
        if tool.startswith("tr_"):
            args.setdefault("reason", "because")
        bound = self.tools.get(tool) or SimpleNamespace(name=tool, metadata=metadata)
        adapter = LangChainPolicyAdapter(
            [GatewayPolicy(self.gateway, agent=agent, main=True)], ask=self.person
        )
        message = SimpleNamespace(type="human", id=self.turn, content="")
        request = SimpleNamespace(
            tool_call={"name": tool, "args": args, "id": call_id},
            tool=bound,
            state={"messages": [message]},
        )

        async def _run(_request: Any) -> Any:
            if tool not in self.tools:
                return "RAN"
            return await self.tools[tool].ainvoke(args)

        async def _go() -> Any:
            var_child_runnable_config.set({"configurable": {"thread_id": chat}})
            answer = await adapter.awrap_tool_call(request, _run)
            await self.before_the_loop_ends()
            return answer

        result = asyncio.run(_go())
        content = getattr(result, "content", result)
        try:
            return json.loads(content)
        except (TypeError, ValueError):
            return {"text": content}

    async def before_the_loop_ends(self) -> None:
        """Every call has an event loop of its own; background commands live in it."""

    def questions(self) -> int:
        """How many questions since the last time this was read."""
        count = len(self.person.asked)
        self.person.asked = []
        return count


def a_question(tool: str = "tr_execute", *, reason: str = "because", **args: Any) -> dict[str, Any]:
    """The question the gateway really asks about one call, as a surface gets it."""
    person = Person()
    args = args or {"command": "true"}
    with tempfile.TemporaryDirectory() as tmp:
        gateway = Gateway(Path(tmp) / "project", store=AccessStore(Path(tmp) / "access"))
        call = gateway.authorize_call(tool, {**args, "reason": reason}, agent="main", ask=person)
        asyncio.run(call)
    (prompt,) = person.asked
    return prompt
