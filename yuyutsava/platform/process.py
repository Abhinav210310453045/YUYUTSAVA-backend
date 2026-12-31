"""OS-invariant process management.

Replaces POSIX-only idioms (``os.kill(pid, 0)``, ``os.kill(pid, SIGTERM)``,
``os.getpgid``/``os.killpg``, ``start_new_session=True``) with psutil-backed
helpers that behave the same on Windows, macOS and Linux.

Windows notes baked in here so callers never think about them:
* No SIGTERM/SIGKILL — psutil ``terminate()`` maps to TerminateProcess.
* No process groups — ``kill_tree`` walks psutil children recursively instead
  of signalling a pgid.
* ``start_new_session`` is silently ignored — detached spawn uses
  ``CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS`` creationflags.
* ``signal.signal`` only accepts a small signal set — handler installation
  registers SIGBREAK instead of SIGHUP-style extras.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import psutil

logger = logging.getLogger("yuyutsava.platform.process")

_IS_WINDOWS = sys.platform == "win32"


def pid_alive(pid: int) -> bool:
    """True if *pid* refers to a live process (cross-platform ``kill(pid, 0)``)."""
    if pid <= 0:
        return False
    try:
        return psutil.pid_exists(pid)
    except (psutil.Error, OSError):  # e.g. denied access to another user's process table
        return False


def terminate_pid(pid: int, *, timeout: float = 5.0, then_kill: bool = True) -> bool:
    """Gracefully terminate *pid*; escalate to a hard kill after *timeout*.

    Returns True when the process is gone (or was already gone), False when it
    survived even the hard kill. Never raises for a missing process.
    """
    try:
        proc = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return True
    except psutil.AccessDenied:
        return False
    try:
        proc.terminate()
        proc.wait(timeout=timeout)
        return True
    except psutil.NoSuchProcess:
        return True
    except psutil.TimeoutExpired:
        if not then_kill:
            return False
        try:
            proc.kill()
            proc.wait(timeout=2.0)
            return True
        except (psutil.NoSuchProcess, psutil.TimeoutExpired):
            return not pid_alive(pid)
    except psutil.AccessDenied:
        return False


def kill_tree(pid: int, *, timeout: float = 5.0) -> None:
    """Terminate *pid* and every descendant (replaces ``os.killpg``).

    Children are collected before the parent dies (so nothing is orphaned),
    terminated gracefully, then force-killed after *timeout*.
    """
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    try:
        procs = parent.children(recursive=True)
    except psutil.NoSuchProcess:
        procs = []
    procs.append(parent)

    for p in procs:
        try:
            p.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(procs, timeout=timeout)
    for p in alive:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass


def spawn_detached(
    cmd: Sequence[str],
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    stdin: Any = subprocess.DEVNULL,
    stdout: Any = subprocess.DEVNULL,
    stderr: Any = subprocess.DEVNULL,
) -> subprocess.Popen:
    """Spawn *cmd* detached from our terminal/session on any OS.

    POSIX: ``start_new_session=True`` (own session + process group, so a
    Ctrl+C on us never reaches the child, and ``kill_tree`` can reap it).
    Windows: ``CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS`` — the closest
    equivalent (no console, own group for CTRL_BREAK delivery). The executable
    is also resolved via ``shutil.which`` there: CreateProcess only finds
    ``.exe`` files by bare name, while ``which`` honours PATHEXT — without it,
    batch-shim commands like ``npm`` (really ``npm.cmd``) never launch.
    """
    cmd = list(cmd)
    if _IS_WINDOWS:
        resolved = shutil.which(cmd[0])
        if resolved is not None:
            cmd[0] = resolved
    kwargs: dict[str, Any] = {
        "cwd": str(cwd) if cwd is not None else None,
        "env": env,
        "stdin": stdin,
        "stdout": stdout,
        "stderr": stderr,
    }
    if _IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


#: How long a finished command's output may stay open, held by a program it left
#: running, before the command counts as done anyway.
_PIPE_GRACE_SEC = 0.5

#: Marks every program one command started, so the strays can be found again.
_RUN_MARK = "YUYUTSAVA_RUN"


def _stop_run(pid: int, mark: str) -> None:
    """Kill everything the command *pid* started, whatever it did to get away.

    Three nets, because each misses something: the process tree (a program whose
    parent has exited is no longer in it), the process group (one that started its
    own session has left it), and *mark* in the environment, which is inherited.
    """
    victims: dict[int, psutil.Process] = {}
    try:
        parent = psutil.Process(pid)
        for proc in (*parent.children(recursive=True), parent):
            victims[proc.pid] = proc
    except psutil.NoSuchProcess:
        pass
    for proc in psutil.process_iter():
        try:
            if proc.environ().get(_RUN_MARK) == mark:
                victims[proc.pid] = proc
        except (psutil.Error, OSError):  # another user's program, or one just gone
            continue
    if not _IS_WINDOWS:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    for proc in victims.values():
        try:
            proc.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(list(victims.values()), timeout=2.0)


def _marked_env(env: dict[str, str] | None, mark: str) -> dict[str, str]:
    return {**(os.environ if env is None else env), _RUN_MARK: mark}


async def run_capture(
    argv: Sequence[str],
    *,
    cwd: Path | str | None = None,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
    stop_leftovers: bool = False,
    pass_fds: Sequence[int] = (),
) -> tuple[bytes, bytes, int]:
    """Run *argv* to completion and capture output as ``(stdout, stderr, rc)`` bytes.

    Loop-agnostic by design. On Windows the daemon runs on a
    ``SelectorEventLoop`` (psycopg's async pool requires it — see
    ``yuyutsava.aio.run``), and that loop cannot ``create_subprocess_exec``. So
    on Windows a blocking ``Popen`` runs in a worker thread; on POSIX we use the
    native asyncio subprocess path.

    Raises :class:`asyncio.TimeoutError` when *timeout* is exceeded, after
    stopping the command **and everything it started**. Being cancelled stops it
    too. A command that ends while something it left running still holds its
    output counts as done; that program keeps running unless *stop_leftovers*.

    The command gets no stdin: it is an agent's, and must not read what the user
    is typing. *pass_fds* stay open in it (POSIX). Only for *one-shot* commands (spawn → read to completion);
    streaming/long-lived children still need the asyncio subprocess API and a
    Proactor loop.
    """
    cwd_s = str(cwd) if cwd is not None else None
    mark = uuid.uuid4().hex
    child_env = _marked_env(env, mark)
    if _IS_WINDOWS:
        return await asyncio.to_thread(
            _run_blocking, list(argv), cwd_s, child_env, mark, timeout, stop_leftovers
        )

    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd_s,
        env=child_env,
        start_new_session=True,
        pass_fds=tuple(pass_fds),
    )
    assert proc.stdout is not None and proc.stderr is not None  # noqa: S101 — both are PIPE
    out, err = bytearray(), bytearray()
    readers = [
        asyncio.ensure_future(_drain(proc.stdout, out)),
        asyncio.ensure_future(_drain(proc.stderr, err)),
    ]
    finished = False
    try:
        rc = await asyncio.wait_for(_exit_code(proc), timeout=timeout)
        await asyncio.wait(readers, timeout=_PIPE_GRACE_SEC)
        finished = True
    finally:
        if stop_leftovers or not finished:
            # Not awaited in a way a second cancellation could cut short.
            await asyncio.shield(asyncio.to_thread(_stop_run, proc.pid, mark))
            await _exit_code(proc)
        for reader in readers:
            reader.cancel()
        # Lets go of a pipe that a program left running still holds.
        proc._transport.close()  # type: ignore[attr-defined]  # noqa: SLF001 — asyncio has no public way
    return bytes(out), bytes(err), rc


async def _exit_code(proc: asyncio.subprocess.Process) -> int:
    """The exit code, as soon as the program ends.

    Not ``proc.wait()``: that also waits for its output to close, which a program
    left running in the background can hold open for as long as it likes.
    """
    pause = 0.002
    while proc.returncode is None:
        await asyncio.sleep(pause)
        pause = min(pause * 2, 0.05)
    return proc.returncode


async def _drain(stream: asyncio.StreamReader, into: bytearray) -> None:
    """Read *stream* to its end, keeping what is read so far in *into*."""
    while chunk := await stream.read(65536):
        into.extend(chunk)


def _run_blocking(  # noqa: PLR0913 — run_capture's own arguments, on a worker thread
    argv: list[str],
    cwd: str | None,
    env: dict[str, str],
    mark: str,
    timeout: float | None,
    stop_leftovers: bool,
) -> tuple[bytes, bytes, int]:
    """The Windows half of :func:`run_capture`. Threads read the output, so a
    program left running cannot hold the command open."""
    proc = subprocess.Popen(  # noqa: S603 — argv is explicit, no shell
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
    )
    out, err = bytearray(), bytearray()

    def _read(stream: Any, into: bytearray) -> None:
        while chunk := stream.read1(65536):
            into.extend(chunk)

    readers = [
        threading.Thread(target=_read, args=(proc.stdout, out), daemon=True),
        threading.Thread(target=_read, args=(proc.stderr, err), daemon=True),
    ]
    for reader in readers:
        reader.start()
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _stop_run(proc.pid, mark)
        raise asyncio.TimeoutError(str(exc)) from exc
    for reader in readers:
        reader.join(_PIPE_GRACE_SEC)
    if stop_leftovers:
        _stop_run(proc.pid, mark)
    return bytes(out), bytes(err), rc


def install_terminate_handler(callback: Callable[[], None]) -> None:
    """Register *callback* for the "please stop" signals available on this OS.

    POSIX: SIGINT + SIGTERM. Windows: SIGINT + SIGBREAK (SIGTERM cannot be
    delivered to a Windows process; TerminateProcess is not catchable).
    Intended for standalone child processes (_voice_proc / _webcam_proc).
    """

    def _handler(_signum, _frame) -> None:
        callback()

    signal.signal(signal.SIGINT, _handler)
    if _IS_WINDOWS:
        sigbreak = getattr(signal, "SIGBREAK", None)
        if sigbreak is not None:
            signal.signal(sigbreak, _handler)
    else:
        signal.signal(signal.SIGTERM, _handler)
