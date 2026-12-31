"""TaskRunner tools: Running commands and scripts.

Split out of the 609-line ``bind_tools`` (`R-RDB-02`); the factory in
``__init__`` assembles the families.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.tools import BaseTool, tool

from yuyutsava.agents.task_runner.tools.support import (
    ToolContext,
    resolve_path,
)
from yuyutsava.models.operations import OperationRequest, OperationType
from yuyutsava.run_context import thread_id_from_runtime

_log = logging.getLogger("yuyutsava.agents.task_runner.tools.shell")


def make_shell_tools(ctx: ToolContext) -> list[BaseTool]:
    """Build the shell tools bound to one workspace."""
    agent, workspace_root, agent_name = ctx.agent, ctx.workspace_root, ctx.agent_name

    @tool
    async def tr_execute_in_sandbox(  # noqa: PLR0913 — what the model may say about a command
        command: str,
        reason: str,
        folder: str = "",
        timeout: int = 0,
        delete: list[str] | None = None,
        hosts: list[str] | None = None,
        read: list[str] | None = None,
        background: str = "",
    ) -> str:
        """Run a shell command in the sandbox (no question asked). Returns JSON {status, result: {stdout, stderr, exit_code}, error}.

        It starts in the sandbox dir, or in the workspace folder you name in folder:
        use that and not cd, and run one command at a time, so the user's yes counts
        for the next one like it. It can read and change files in the workspace, and
        read nothing else of the user's. It cannot delete or rename there and has no network, unless you say what it needs:
        delete, hosts and read. Many programs save a file by renaming a new one over
        it, so installers, builds, formatters and git need delete. Each asks the
        user once, so name everything the command needs the first time.
        Script lifecycle: tr_write_file → this → read result.stdout → tr_delete_file.
        Do NOT tr_read_file a script you just wrote; read the execution result.

        Args:
            command: Shell command to run.
            reason: Why you are running this command.
            folder: Workspace folder to start in, "." for the workspace itself.
            timeout: Max seconds. 0 is the usual: 120, and no limit in the background.
            delete: Workspace folders it may delete and rename in, e.g. ["node_modules"].
            hosts: Websites it may connect to, e.g. ["registry.npmjs.org"].
                "localhost" for servers on this computer, also one it starts itself.
            read: Private files it needs (.env), or files outside the workspace.
            background: Leave it empty to wait for the command. "job" lets it go on in
                the background and tells you when it ends: for anything longer than a
                minute, and for several side by side. "server" is for what is meant to
                keep running. Both answer at once with a number, for
                tr_command_output, tr_command_input and tr_command_stop.
        """
        _log.debug("[tr_execute_in_sandbox] cmd=%s", command[:200])
        request = OperationRequest(
            requesting_agent=agent_name,
            operation=OperationType.EXECUTE,
            tool="tr_execute_in_sandbox",
            args={
                "command": command,
                "folder": folder,
                "delete": delete,
                "hosts": hosts,
                "read": read,
                "reason": reason,
                "background": background,
            },
            options={"command": command, **_how(ctx, timeout, background)},
        )
        response = await agent.handle(request)
        _log.debug("[tr_execute_in_sandbox] status=%s", response.status)
        return response.model_dump_json()

    @tool
    async def tr_run_python(
        script_path: str,
        reason: str,
        timeout: int = 0,
        delete: list[str] | None = None,
        hosts: list[str] | None = None,
        read: list[str] | None = None,
        background: str = "",
    ) -> str:
        """Run a Python script in the sandbox with the daemon's own interpreter (no question asked).

        PORTABLE — runs identically on Windows/macOS/Linux (uses sys.executable,
        no shell, no quoting). Prefer this over writing a bash/.sh script for ANY
        custom multi-step logic (file wrangling, parsing, batch ops, moving/copying/
        unzipping files). Returns JSON {status, result: {stdout, stderr, exit_code}, error}.

        Lifecycle: tr_write_file('script.py', ...) → tr_run_python('script.py') →
        read result.stdout → tr_delete_file (or keep it under .yuyutsava/scripts/
        when it is reusable). CWD = sandbox dir; reference workspace files by
        absolute path, write outputs with relative paths. Do NOT tr_read_file
        the script you just wrote — read the execution result.

        Args:
            script_path: Path to the .py file to run (absolute, or relative to workspace).
            reason: Why you are running this script.
            timeout: Max seconds. 0 is the usual: 120, and no limit in the background.
            delete: Workspace folders it may delete and rename in; asks the user.
            hosts: Websites it may connect to; asks the user.
            read: Private files it needs (.env), or files outside the workspace; asks.
            background: "job" or "server", as in tr_execute_in_sandbox.
        """
        real = resolve_path(script_path, workspace_root)
        _log.debug("[tr_run_python] script=%s", real)
        request = OperationRequest(
            requesting_agent=agent_name,
            operation=OperationType.PYTHON,
            tool="tr_run_python",
            args={
                "script_path": script_path,
                "delete": delete,
                "hosts": hosts,
                "read": read,
                "reason": reason,
                "background": background,
            },
            path=real,
            options=_how(ctx, timeout, background),
        )
        response = await agent.handle(request)
        _log.debug("[tr_run_python] status=%s", response.status)
        return response.model_dump_json()

    @tool
    async def tr_execute(
        command: str,
        reason: str,
        timeout: int = 0,
        elevated: bool = False,
        background: str = "",
    ) -> str:
        """Run a native shell command on the host (workspace cwd, all of the user's rights, asks the user).

        The command runs in the host's NATIVE shell — PowerShell on Windows,
        bash on macOS/Linux — so write OS-native syntax for the current host
        (call tr_sysinfo if unsure which OS this is). Use this only for what the
        sandbox cannot do: administration (services, system installs), and files
        outside the workspace. For everything else use tr_execute_in_sandbox or
        tr_run_python, which don't ask.

        Set elevated=True for commands needing admin/root — this triggers the OS
        elevation prompt (UAC on Windows, admin auth on macOS, pkexec/sudo on
        Linux). Elevated runs are CRITICAL: the user is asked fresh every time.

        Args:
            command: Native shell command (PowerShell on Windows, bash on POSIX).
            reason:  Why you need to run this (shown to user in permission prompt).
            timeout: Max seconds. 0 is the usual: 120, and no limit in the background.
            elevated: Run with admin/root via the OS elevation prompt.
            background: "job" or "server", as in tr_execute_in_sandbox. Not with elevated.
        """
        _log.debug("[tr_execute] cmd=%s elevated=%s", command[:200], elevated)
        request = OperationRequest(
            requesting_agent=agent_name,
            operation=OperationType.EXECUTE,
            tool="tr_execute",
            args={
                "command": command,
                "elevated": elevated,
                "reason": reason,
                "background": background,
            },
            options={
                "command": command,
                "cwd": str(workspace_root),
                **_how(ctx, timeout, background),
            },
        )
        response = await agent.handle(request)
        _log.debug("[tr_execute] status=%s", response.status)
        return response.model_dump_json()

    return [
        tr_execute_in_sandbox,
        tr_run_python,
        tr_execute,
    ]


#: How long a command that is waited for may take, unless the agent says.
_USUAL_LIMIT = 120


def _how(ctx: ToolContext, timeout: int, background: str) -> dict[str, Any]:
    """The part of an operation's options that says whether it is waited for."""
    if not background:
        return {"timeout": timeout or _USUAL_LIMIT}
    # Only its main agent stays in a chat to hear how a command ended.
    chat = thread_id_from_runtime(default="") if ctx.background else ""
    return {"background": background, "limit": timeout, "chat": chat}
