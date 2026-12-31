"""Running one command in the sandbox of this computer.

:func:`status` says which kind there is, or why there is none and what would give
one. :class:`Sandbox` is what the ``tr_*`` tools hand their commands to.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import sys
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from yuyutsava.config.execution import ExecutionSettings
from yuyutsava.permissions import NotPermitted, Permit
from yuyutsava.platform import host_profile
from yuyutsava.platform.process import run_capture
from yuyutsava.sandbox import bubblewrap, docker, seatbelt
from yuyutsava.sandbox.launch import Launch
from yuyutsava.sandbox.proxy import WebGate
from yuyutsava.sandbox.spec import spec_for
from yuyutsava.storage.paths import WorkspaceLayout

logger = logging.getLogger("yuyutsava.sandbox")


@dataclass(frozen=True)
class Status:
    """Which sandbox commands get. ``kind`` is empty when there is none."""

    kind: str
    #: One line for a person: what it is, or what is missing.
    says: str
    #: How to get one, when there is none.
    fix: str = ""
    #: Whether a command may write in the project without being allowed to delete
    #: there too. Not every system can tell the two apart.
    writes_project: bool = False

    @property
    def ready(self) -> bool:
        return bool(self.kind)


#: How long "there is no sandbox" is believed before looking again: the user may
#: have started Docker or installed bubblewrap since.
_LOOK_AGAIN_SEC = 15.0

_known: dict[tuple[str, str], tuple[float, Status]] = {}


def status(settings: ExecutionSettings) -> Status:
    """What this computer has for *settings*. Runs programs the first time."""
    key = (settings.mode, settings.docker.image)
    seen, known = _known.get(key, (0.0, None))
    if known is None or (not known.ready and time.monotonic() - seen > _LOOK_AGAIN_SEC):
        known = _look(settings)
        _known[key] = (time.monotonic(), known)
    return known


def _look(settings: ExecutionSettings) -> Status:
    if settings.mode == "docker":
        why, fix = docker.missing(settings.docker.image)
        if why:
            return Status("", why, fix)
        return Status(
            "docker",
            "Commands run in Docker.",
            writes_project=bubblewrap.can_forbid_deleting(),
        )
    host = host_profile()
    if host.is_macos:
        if seatbelt.works():
            return Status("seatbelt", "Commands run in the Mac's own sandbox.", writes_project=True)
        return Status("", "The Mac's sandbox does not work inside another sandbox.")
    if host.is_linux:
        why = bubblewrap.missing()
        if why:
            return Status("", why, bubblewrap.how_to_get_it())
        return Status(
            "bubblewrap",
            "Commands run in a bubblewrap sandbox.",
            writes_project=bubblewrap.can_forbid_deleting(),
        )
    return Status(
        "",
        "Windows has no sandbox YUYUTSAVA can use by itself.",
        "Start Docker Desktop and run `yuyutsava config set YUYUTSAVA_EXECUTION docker`, or "
        "use YUYUTSAVA in WSL2.",
    )


#: What programs print when the sandbox stopped them, on any system.
_BLOCKED = re.compile(
    r"operation not permitted|read-only file system|permission denied|EPERM|EROFS|EACCES", re.I
)
_NO_NETWORK = re.compile(
    r"could not resolve|name resolution|nodename nor servname|ENOTFOUND|EAI_AGAIN|"
    r"network is unreachable|failed to resolve|no route to host|proxy.{0,40}403|403 forbidden",
    re.I,
)


def _hint(
    found: Status,
    stdout: str,
    stderr: str,
    exit_code: int,
    refused: Sequence[str],
    *,
    may_delete: bool,
) -> str:
    """What to ask for, when the sandbox is likely why a command failed."""
    said = f"{stderr}\n{stdout[-4000:]}"
    hints = []
    if refused:
        hints.append(f"It tried to reach {', '.join(refused)}: name what it needs in hosts=.")
    elif _NO_NETWORK.search(stderr):
        hints.append("It has no network: name the websites it needs in hosts=.")
    if exit_code and _BLOCKED.search(said):
        hints.append(
            "The sandbox blocked something. In the workspace a command may "
            + ("write but not delete or rename" if found.writes_project else "only read")
            + ": name the folders it needs to change in delete=, and .git itself if it uses git. "
            "Files outside the workspace, and private ones like .env, are hidden: name them in "
            "read=. What `git init`, `git clone` and `git config` write would run outside the "
            "sandbox later, so those need tr_execute."
        )
    elif exit_code and not hints and not may_delete:
        # `python -m venv` and others only say that a step of theirs failed.
        limit = "delete or rename" if found.writes_project else "change files"
        hints.append(f"If this had to {limit} in the workspace, name the folder in delete=.")
    return " ".join(f"[sandbox] {h}" for h in hints)


class ExecBackend(Protocol):
    """What the ``tr_*`` tools hand an allowed command to."""

    #: Whether what runs here is really kept from the rest of the computer. The
    #: gateway asks about every command when it is not.
    @property
    def sandboxed(self) -> bool: ...

    def note(self) -> str:
        """A sentence for the agent's prompt, when this place has a peculiarity."""
        ...

    async def run(self, command: str, cwd: Path, timeout: int, permit: Permit) -> dict: ...

    async def run_python(self, script: Path, cwd: Path, timeout: int, permit: Permit) -> dict: ...

    def open(
        self, command: str, cwd: Path, permit: Permit
    ) -> AbstractAsyncContextManager[Launch]: ...

    def open_python(
        self, script: Path, cwd: Path, permit: Permit
    ) -> AbstractAsyncContextManager[Launch]: ...


class Sandbox:
    """This computer's sandbox. Without one it runs nothing."""

    def __init__(self, settings: ExecutionSettings, layout: WorkspaceLayout) -> None:
        self._settings = settings
        self._layout = layout

    @property
    def status(self) -> Status:
        return status(self._settings)

    @property
    def sandboxed(self) -> bool:
        return self.status.ready

    def note(self) -> str:
        found = self.status
        if not found.ready:
            return "There is no sandbox on this computer, so every command asks the user."
        said = ""
        if found.kind == "docker":
            said = (
                "Commands run in a Linux container (Docker), without the programs installed on "
                "this computer."
            )
        if not found.writes_project:
            said += (
                " The workspace is read-only for a command until you name the folders it changes "
                "in delete=."
            )
        if found.kind == "docker" and host_profile().is_windows:
            state = docker.inside_path(str(self._layout.state), self._layout)
            root = docker.inside_path(str(self._layout.root), self._layout)
            said += (
                f" In a command {self._layout.root} is {root} and {self._layout.state} is {state}. "
                "Every other tool takes the Windows paths."
            )
        return said.strip()

    async def run(self, command: str, cwd: Path, timeout: int, permit: Permit) -> dict:
        return await self._run(["/bin/sh", "-c", command], cwd, timeout, permit)

    async def run_python(self, script: Path, cwd: Path, timeout: int, permit: Permit) -> dict:
        return await self._run(self._python(script), cwd, timeout, permit)

    def _python(self, script: Path) -> list[str]:
        if self._settings.mode == "docker":
            return ["python3", docker.inside_path(str(script), self._layout)]
        return [sys.executable, str(script)]

    def open(self, command: str, cwd: Path, permit: Permit) -> AbstractAsyncContextManager[Launch]:
        """*command*, ready to start and to stay: see :class:`Launch`."""
        return self._prepared(["/bin/sh", "-c", command], cwd, permit, typed_into=True)

    def open_python(
        self, script: Path, cwd: Path, permit: Permit
    ) -> AbstractAsyncContextManager[Launch]:
        return self._prepared(self._python(script), cwd, permit, typed_into=True)

    @contextlib.asynccontextmanager
    async def _prepared(
        self, command: list[str], cwd: Path, permit: Permit, *, typed_into: bool = False
    ) -> AsyncIterator[Launch]:
        spec = spec_for(permit, self._layout, cwd)
        found = await asyncio.to_thread(status, self._settings)
        async with WebGate(spec.hosts) as gate:

            def explain(out: str, err: str, code: int) -> str:
                return _hint(found, out, err, code, gate.refused, may_delete=bool(spec.delete_in))

            if found.kind == "seatbelt":
                spec = replace(spec, env={**spec.env, **gate.env()})
                argv = seatbelt.argv(spec, gate.port, command)
                launch = Launch(argv, dict(spec.env), spec.cwd, explain=explain)
                yield launch
            elif found.kind == "bubblewrap":
                async with bubblewrap.prepared(spec, gate, command) as launch:
                    launch.explain = explain
                    yield launch
            elif found.kind == "docker":
                async with docker.prepared(
                    spec,
                    gate,
                    command,
                    self._settings.docker,
                    self._layout,
                    typed_into=typed_into,
                ) as launch:
                    launch.explain = explain
                    yield launch
            else:
                raise NotPermitted(
                    f"it was allowed in the sandbox, and there is none: {found.says}"
                )

    async def _run(self, command: list[str], cwd: Path, timeout: int, permit: Permit) -> dict:
        async with self._prepared(command, cwd, permit) as launch:
            out, err, code = await run_capture(
                launch.argv,
                cwd=launch.cwd,
                env=launch.env,
                timeout=timeout,
                stop_leftovers=launch.stop_leftovers,
                pass_fds=launch.pass_fds,
            )
            launch.finished = True
            stdout, stderr = (b.decode(errors="replace").strip() for b in (out, err))
            hint = launch.explain(stdout, stderr, code)
        more = "\n".join(filter(None, [hint, set_aside_note(launch.notes)]))
        return {"stdout": stdout, "stderr": f"{stderr}\n{more}".strip(), "exit_code": code}


def set_aside_note(planted: Sequence[str]) -> str:
    """What the agent is told about files that were moved out of the project."""
    if not planted:
        return ""
    return (
        f"[sandbox] {', '.join(planted)} runs in other programs later, so it was moved "
        "to the scratch folder. Write such a file with tr_write_file, which asks."
    )
