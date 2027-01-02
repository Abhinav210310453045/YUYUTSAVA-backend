"""The tr_* tools act through the agent they are bound to, and no other.

`R-GLB-01`. The tools used to be bound to a per-workspace agent cached in the
module, so one stack's gate replaced another's. Now each stack builds its own
gateway, and binding one agent's tools cannot touch another's.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from yuyutsava.agents.task_runner.agent import TaskRunnerAgent
from yuyutsava.agents.task_runner.tools import bind_tools
from yuyutsava.models.operations import OperationResponse
from yuyutsava.storage.paths import WorkspaceLayout


class _Recording(TaskRunnerAgent):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.requests: list = []

    async def handle(self, request):
        self.requests.append(request)
        return OperationResponse(
            request_id=request.request_id,
            operation_id="op",
            status="success",
            operation=request.operation.value,
        )


def _tool(tools, name: str):
    return next(t for t in tools if t.name == name)


class ToolsUseTheirOwnGateway(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_call_goes_through_the_bound_agent(self) -> None:
        mine, other = _Recording(self.ws), _Recording(self.ws)
        tools = bind_tools(mine, agent_name="gp")
        out = asyncio.run(_tool(tools, "tr_ls").ainvoke({"path": str(self.ws), "reason": "look"}))
        self.assertEqual(json.loads(out)["status"], "success")
        self.assertEqual(len(mine.requests), 1)
        self.assertEqual(mine.requests[0].requesting_agent, "gp")
        self.assertEqual(other.requests, [])

    def test_binding_one_agent_leaves_another_agents_gateway_alone(self) -> None:
        first, second = TaskRunnerAgent(self.ws), TaskRunnerAgent(self.ws)
        gateway = first.gateway
        bind_tools(first)
        bind_tools(second)
        self.assertIs(first.gateway, gateway)
        self.assertIsNot(second.gateway, gateway)

    def test_the_exec_backend_is_installed_on_the_bound_agent(self) -> None:
        agent, backend = TaskRunnerAgent(self.ws), object()
        bind_tools(agent, exec_backend=backend)
        self.assertIs(agent.exec_backend, backend)

    def test_the_default_sandbox_is_the_layouts(self) -> None:
        self.assertEqual(
            TaskRunnerAgent(self.ws).sandbox_root, WorkspaceLayout.for_workspace(self.ws).sandbox
        )


if __name__ == "__main__":
    unittest.main()
