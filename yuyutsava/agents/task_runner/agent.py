"""
TaskRunnerAgent — runs the ``tr_*`` tools' operations, each with a permit.

Whether an operation may run is the permission gateway's decision
(:mod:`yuyutsava.permissions`), the same one every other tool goes through. This
class holds that gateway for one project, gets the permit for each call, and runs
the operation on exactly what the permit names.

A call normally arrives with its permit: the ``GatewayPolicy`` in front of every
agent's tools asked for it. One that does not is decided here, by the same
gateway, so there is no path to the disk or a shell without one.

Usage (typically via tools.py):
    agent = TaskRunnerAgent(workspace_root)
    response = await agent.handle(request)
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

from yuyutsava.agents.task_runner.commands import CannotStay, Commands
from yuyutsava.agents.task_runner.dispatch import run_operation
from yuyutsava.config.execution import ExecutionSettings
from yuyutsava.models.operations import OperationRequest, OperationResponse
from yuyutsava.permissions import Gateway, NotPermitted, Permit, current_permit
from yuyutsava.sandbox import ExecBackend, Sandbox
from yuyutsava.storage.paths import WorkspaceLayout

logger = logging.getLogger("yuyutsava.task_runner")

# Error code constants
_EC_USER_DENIED = "TR003"
_EC_RULE_DENIED = "TR004"
_EC_EXEC_ERROR = "TR005"


class TaskRunnerAgent:
    """Runs operations for the agents working in one project.

    Instantiate once per workspace and share across all agents that need
    access to the filesystem (DeepAgent + any sub-agents).
    """

    def __init__(
        self,
        workspace_root: Path,
        sandbox_root: Path | None = None,
        *,
        gateway: Gateway | None = None,
        execution: ExecutionSettings | None = None,
        longest_command: int | None = None,
    ) -> None:
        self.workspace_root: Path = workspace_root.resolve()
        layout = WorkspaceLayout.for_workspace(self.workspace_root, sandbox_override=sandbox_root)
        # Default sandbox = <ws>/.yuyutsava/sandbox — from the one layout helper.
        self.sandbox_root: Path = layout.sandbox
        #: Where commands run once allowed.
        self.exec_backend: ExecBackend = Sandbox(execution or ExecutionSettings.from_env(), layout)
        self._longest_command = longest_command
        self.gateway = gateway or Gateway(self.workspace_root, layout=layout)
        self.gateway.sandbox_ready = lambda: self.exec_backend.sandboxed
        self._commands: Commands | None = None

    @property
    def commands(self) -> Commands | None:
        """The commands that go on in the background, in a chat that can have them."""
        return self._commands

    @commands.setter
    def commands(self, commands: Commands | None) -> None:
        self._commands = commands

        def running(chat: str, number: int) -> tuple[str, bool] | None:
            found = commands.find(chat, number) if commands is not None else None
            return (found.text, found.sandboxed) if found is not None else None

        self.gateway.running_command = running

    async def refusal(self, tool: str, args: dict[str, Any], agent: str) -> str:
        """Why *tool* may not go ahead, or ``""``. For a call that is no operation."""
        if current_permit(tool) is not None:
            return ""
        decision = await self.gateway.authorize_call(tool, args, agent=agent)
        return "" if isinstance(decision, Permit) else decision.message

    async def handle(self, request: OperationRequest) -> OperationResponse:
        """
        Run one operation, if it is allowed.

        Returns an ``OperationResponse`` in ALL cases (success, denied, error).
        Never raises — except to pause for a question.
        """
        operation_id = str(uuid.uuid4())
        permit = current_permit(request.tool)
        if permit is None:
            decision = await self.gateway.authorize_call(
                request.tool, request.args, agent=request.requesting_agent
            )
            if not isinstance(decision, Permit):
                code = _EC_USER_DENIED if decision.by_user else _EC_RULE_DENIED
                return self._answer(request, operation_id, "denied", decision.message, code)
            permit = decision
        return await self._run(request, operation_id, permit)

    async def _run(
        self, request: OperationRequest, operation_id: str, permit: Permit
    ) -> OperationResponse:
        """Execute an allowed operation; an executor exception is an error response."""
        if self._longest_command and "timeout" in request.options:
            asked = int(request.options["timeout"])
            request.options["timeout"] = min(asked, self._longest_command)
        try:
            result = await run_operation(
                request,
                permit,
                exec_backend=self.exec_backend,
                sandbox_root=self.sandbox_root,
                commands=self._commands,
            )
        except NotPermitted as exc:
            logger.warning("TaskRunner | NOT PERMITTED | %s | %s", request.tool, exc)
            return self._answer(request, operation_id, "denied", str(exc), _EC_RULE_DENIED)
        except CannotStay as exc:
            return self._answer(request, operation_id, "error", str(exc), _EC_EXEC_ERROR)
        except TimeoutError:
            # The executor's documented outcome for a command or script that
            # overran its limit: expected, so one line — and a message the agent
            # can act on, where str(TimeoutError()) is empty.
            error_msg = "TimeoutError: did not finish within its time limit and was stopped"
            logger.warning("TaskRunner | EXEC TIMEOUT | %s", request.operation.value)
            return self._answer(request, operation_id, "error", error_msg, _EC_EXEC_ERROR)
        except Exception as exc:  # noqa: BLE001 — returned to the agent as an error
            error_msg = f"{type(exc).__name__}: {exc}"
            logger.error("TaskRunner | EXEC ERROR | %s", error_msg, exc_info=True)
            return self._answer(request, operation_id, "error", error_msg, _EC_EXEC_ERROR)

        logger.info("TaskRunner | SUCCESS | %s | %s", request.tool, request.path)
        return OperationResponse(
            request_id=request.request_id,
            operation_id=operation_id,
            status="success",
            result=result,
            operation=request.operation.value,
        )

    @staticmethod
    def _answer(
        request: OperationRequest, operation_id: str, status: str, error: str, code: str
    ) -> OperationResponse:
        return OperationResponse(
            request_id=request.request_id,
            operation_id=operation_id,
            status=status,  # type: ignore[arg-type]
            error=error,
            error_code=code,
            operation=request.operation.value,
        )
