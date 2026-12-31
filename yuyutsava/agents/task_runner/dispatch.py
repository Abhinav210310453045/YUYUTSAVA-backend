"""What an allowed operation runs: one executor call per operation type.

Every path comes out of the permit (:meth:`~yuyutsava.permissions.Permit.path`),
which gives the real one that was allowed and checks that it still is. Every
command comes out of it too. An operation the permit does not name raises.
"""

from __future__ import annotations

import asyncio
import sys
from contextlib import AbstractAsyncContextManager
from pathlib import Path

from yuyutsava.agents.task_runner import executor as _exec
from yuyutsava.agents.task_runner.commands import CannotStay, Commands
from yuyutsava.models.operations import OperationRequest, OperationResult, OperationType
from yuyutsava.models.results import (
    BackgroundResult,
    DeleteResult,
    DirEntry,
    ListResult,
    ReadResult,
    ShellResult,
    WriteResult,
)
from yuyutsava.models.tool_messages import SuppressedContentNotice
from yuyutsava.permissions import NotPermitted, Permit
from yuyutsava.permissions.facts import Do, Run
from yuyutsava.platform import host_profile
from yuyutsava.sandbox import ExecBackend
from yuyutsava.sandbox.launch import Launch


def _shell_result(raw: dict) -> ShellResult:
    return ShellResult(stdout=raw["stdout"], stderr=raw["stderr"], exit_code=raw["exit_code"])


def _max_entries(ctx: dict) -> int:
    value = ctx.get("max_entries", 500)
    return int(value) if isinstance(value, (int, float, str)) else 500


def _list_result(path: Path, pattern: str | None, data: dict) -> ListResult:
    entries = [DirEntry(**e) for e in data["entries"]]
    return ListResult(
        root=str(path),
        pattern=pattern,
        entries=entries,
        returned=len(entries),
        total=data["total"],
        has_more=data["has_more"],
    )


async def run_operation(
    request: OperationRequest,
    permit: Permit,
    *,
    exec_backend: ExecBackend,
    sandbox_root: Path,
    commands: Commands | None = None,
) -> OperationResult:
    """Run *request* as *permit* allows it and return its typed result.

    ``exec_backend`` decides where sandboxed commands and scripts run;
    ``sandbox_root`` is their working directory. ``commands`` takes the ones that go on
    in the background. Executor errors propagate — the
    caller turns them into an error response.
    """
    options = request.options

    def allowed(do: Do) -> Path:
        return permit.path(do, request.path)

    match request.operation:
        case OperationType.READ:
            return await _read(allowed(Do.READ), options)
        case OperationType.WRITE:
            path = allowed(Do.CHANGE)
            await _exec.execute_write(
                path, str(options.get("content", "")), append=bool(options.get("append", False))
            )
            return WriteResult(written_to=str(path))
        case OperationType.DELETE:
            path = allowed(Do.DELETE)
            await _exec.execute_delete(path)
            return DeleteResult(deleted=str(path))
        case OperationType.LIST:
            path = allowed(Do.READ)
            data = await _exec.execute_list(path, max_entries=_max_entries(options))
            return _list_result(path, None, data)
        case OperationType.GLOB:
            path = allowed(Do.READ)
            pattern = str(options.get("pattern", "*"))
            data = await _exec.execute_glob(
                path,
                pattern,
                max_entries=_max_entries(options),
                look=permit.zones.search(str(path)),
            )
            return _list_result(path, pattern, data)
        case OperationType.SEARCH:
            path = allowed(Do.READ)
            look = permit.zones.search(str(path))
            return _shell_result(await _exec.execute_grep(path=path, look=look, **options))
        case OperationType.FETCH:
            dest = allowed(Do.CHANGE)
            return _shell_result(await _exec.execute_fetch(dest=dest, **options))
        case OperationType.PYTHON:
            script = allowed(Do.READ)
            if options.get("background"):
                ready = (
                    exec_backend.open_python(script, sandbox_root, permit)
                    if permit.run.sandboxed
                    else _exec.ready([sys.executable, str(script)], sandbox_root)
                )
                return await _leave_running(options, permit, ready, commands)
            timeout = int(options["timeout"])
            if permit.run.sandboxed:
                ran = await exec_backend.run_python(script, sandbox_root, timeout, permit)
            else:
                ran = await _exec.execute_python(script, sandbox_root, timeout)
            return _shell_result(ran)
        case OperationType.EXECUTE if options.get("background"):
            run, cwd = _allowed_command(options, permit, sandbox_root)
            if run.admin:
                raise CannotStay("A command as administrator cannot go on in the background.")
            ready = (
                exec_backend.open(run.command, cwd, permit)
                if run.sandboxed
                else _exec.ready(host_profile().shell_command(run.command), cwd)
            )
            return await _leave_running(options, permit, ready, commands)
        case OperationType.EXECUTE:
            return _shell_result(await _command(options, permit, exec_backend, sandbox_root))


async def _command(
    options: dict, permit: Permit, exec_backend: ExecBackend, sandbox_root: Path
) -> dict:
    """The command the permit names, where it says: in the sandbox, or on the host."""
    run, cwd = _allowed_command(options, permit, sandbox_root)
    timeout = int(options["timeout"])
    if run.sandboxed:
        return await exec_backend.run(run.command, cwd, timeout, permit)
    return await _exec.execute_run(run.command, cwd, timeout, elevated=run.admin)


def _allowed_command(options: dict, permit: Permit, sandbox_root: Path) -> tuple[Run, Path]:
    run = permit.run
    if run.command != str(options["command"]):
        raise NotPermitted("this is not the command that was allowed")
    if run.sandboxed:
        return run, Path(run.folder) if run.folder else sandbox_root
    return run, Path(run.folder or options.get("cwd") or sandbox_root)


async def _leave_running(
    options: dict,
    permit: Permit,
    ready: AbstractAsyncContextManager[Launch],
    commands: Commands | None,
) -> BackgroundResult:
    """Start what was allowed and come back with its number."""
    kind = str(options["background"])
    if kind not in ("job", "server"):
        raise CannotStay('background is "job", "server", or empty to wait for the command.')
    if commands is None or not options.get("chat"):
        raise CannotStay(
            "Nothing can go on in the background here: only the main agent of an open chat can "
            "have that. Leave background empty and wait for it."
        )
    run = permit.run
    command = await commands.start(
        options["chat"],
        run.command,
        ready,
        sandboxed=run.sandboxed,
        lasting=kind == "server",
        timeout=float(options.get("limit") or 0) or None,
    )
    told = (
        f"It keeps running until you stop it. See whether it is up with "
        f'tr_command_output({command.number}, wait=20, until="...").'
        if kind == "server"
        else "You are told when it ends. Go on, or end your turn."
    )
    return BackgroundResult(number=command.number, says=f"Command {command.number} runs. {told}")


async def _read(path: Path, ctx: dict) -> ReadResult:
    """A window of the file, with a notice when more remains.

    ``view`` asks only whether the file may be opened and is there: ``tr_view_file``
    hands its bytes to the model itself.
    """
    if ctx.get("view"):
        if not await asyncio.to_thread(path.is_file):
            raise FileNotFoundError(f"no file at {path}")
        return ReadResult(content="")
    if await _exec.is_media(path):
        raise ValueError(f"{path.name} is not text. Open it with tr_view_file.")
    offset = int(ctx.get("offset", 0))
    limit = ctx.get("limit")
    limit = int(limit) if limit is not None else None
    data = await _exec.execute_read(path, offset=offset, limit=limit)

    notice = None
    if data["has_more"]:
        notice = SuppressedContentNotice.file_too_large(
            tool="tr_read_file",
            path=str(path),
            original_size_chars=len(data["content"]),
            total_lines=data["total_lines"],
            shown_lines=data["offset"] + data["returned_lines"],
        )
    return ReadResult(
        content=data["content"],
        offset=data["offset"],
        limit=limit,
        returned_lines=data["returned_lines"],
        total_lines=data["total_lines"],
        has_more=data["has_more"],
        truncation_notice=notice,
    )
