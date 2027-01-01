"""Commands that go on in the background while the agent and the user carry on.

One :class:`Commands` per chat stack. A command is started here once it is allowed
(:mod:`~yuyutsava.agents.task_runner.dispatch`), read from as it goes, typed into, and
stopped, or it ends by itself. It shares its numbering and its place on screen with the
background subagents: it is a task in the same mirror, started by the same turn.

A chat reaches its own commands and no other's. Everything a command started ends with
it, and all of them end with the chat. Should this program be killed first, the next one
finds what it left by the notes in the output folder, and stops it (:func:`stop_orphans`).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yuyutsava.async_subagents.launch_index import LaunchIndex, LaunchRecord
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.platform.filelock import FileLock
from yuyutsava.platform.process import Program, born, stop_orphan
from yuyutsava.ports.channels import (
    AsyncTaskCompletedPayload,
    AsyncTaskProgressPayload,
    AsyncTaskStartedPayload,
)
from yuyutsava.sandbox.launch import Launch
from yuyutsava.storage.paths import state_dir

logger = logging.getLogger("yuyutsava.task_runner.commands")

#: Background work at once, commands and subagents together.
MOST_AT_ONCE = 8
#: What is kept of one command's output. Beyond it, the oldest goes.
KEEP_BYTES = 20 * 1024 * 1024
#: The end of the output that comes with the news that a command is over.
TAIL_CHARS = 4_000
#: How often its last line is told to those who show it, and its folder looked after.
_TELL_SEC, _LOOK_SEC = 1.0, 5.0

_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
#: The prefix of a command's id, where a subagent's is the host's.
_ID = "command-"


#: Locked in a chat's folder for as long as the chat is open.
_OPEN = "open.lock"
#: Seconds to wait for another chat that is opening and clearing up.
_AT_THE_DOOR = 10.0


class Output:
    """What a command has written, on disk, by position. Safe from any thread."""

    def __init__(self, path: Path, keep: int = KEEP_BYTES) -> None:
        self.path, self._keep = path, keep
        self._lock = threading.Lock()
        #: How much was dropped from the front: positions count from the very start.
        self._dropped = 0
        self.end = 0
        self._last = b""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("wb+")

    def add(self, data: bytes) -> None:
        with self._lock:
            if self._file.closed:
                return
            self._file.seek(0, os.SEEK_END)
            self._file.write(data)
            self.end += len(data)
            self._last = (self._last + data)[-2_000:]
            if self.end - self._dropped > self._keep:
                self._drop_oldest()

    def _drop_oldest(self) -> None:
        """Keep the newer half, so this is rare."""
        self._file.seek(self._keep // 2)
        rest = self._file.read()
        self._dropped = self.end - len(rest)
        self._file.seek(0)
        self._file.truncate()
        self._file.write(rest)

    def read(self, start: int = 0) -> tuple[str, int, bool]:
        """The text from *start* on, where it ends, and whether something is missing."""
        with self._lock:
            if self._file.closed:
                return "", self.end, False
            self._file.seek(max(0, start - self._dropped))
            data = self._file.read()
            return plain(data), self.end, start < self._dropped

    def last_line(self) -> str:
        """The latest line with something in it: what the command is doing."""
        lines = [line.strip() for line in plain(self._last).splitlines()]
        return next((line for line in reversed(lines) if line), "")

    def close(self) -> None:
        with self._lock:
            self._file.close()


def plain(data: bytes) -> str:
    """Output as text: no colours, and of a line drawn over itself the last version."""
    text = _ESCAPES.sub("", data.decode("utf-8", "replace")).replace("\r\n", "\n")
    return "\n".join(line.rsplit("\r", 1)[-1] for line in text.split("\n"))


@dataclass
class Command:
    """One of them."""

    record: LaunchRecord
    text: str
    sandboxed: bool
    output: Output
    program: Program | None = None
    exit_code: int | None = None
    #: The user or the agent stopped it, so its end is no news to them.
    stopped: bool = False
    #: How far the agent has read.
    seen: int = 0
    over: asyncio.Event = field(default_factory=asyncio.Event)
    news: asyncio.Event = field(default_factory=asyncio.Event)
    #: What the sandbox has to add to the output.
    note: str = ""

    @property
    def number(self) -> int:
        return self.record.number

    def tail(self) -> str:
        """The end of what it wrote, for the news that it is over."""
        text, _, _ = self.output.read(self.output.end - TAIL_CHARS)
        return f"{text.strip()}\n{self.note}".strip()

    @property
    def state(self) -> str:
        if not self.over.is_set():
            return "running"
        return "stopped" if self.stopped else "ended"


class CannotStay(RuntimeError):
    """Why a command cannot go on in the background, for the agent."""


class Commands:
    """See the module."""

    @classmethod
    async def open(cls, mirror: AsyncTaskMirror, launches: LaunchIndex) -> Commands:
        """The table of a chat, or of the daemon's chats, once what an earlier one left
        behind is gone. In our own folder: output can hold what is nobody's business."""
        everyones = state_dir() / "commands"
        folder, lock = await asyncio.to_thread(_move_in, everyones)
        return cls(mirror, launches, folder, lock)

    def __init__(
        self,
        mirror: AsyncTaskMirror,
        launches: LaunchIndex,
        folder: Path,
        lock: FileLock | None = None,
    ) -> None:
        self.mirror, self.launches, self._folder, self._lock = mirror, launches, folder, lock
        self._all: dict[str, Command] = {}
        self._driving: dict[str, asyncio.Task[None]] = {}
        #: Called when one ends by itself; the chat's front brings the news to the agent.
        self.on_end: Callable[[Command, MirroredTask], Awaitable[None]] | None = None
        #: Told when one starts, writes and ends, for those who show it.
        self.emit: Callable[[MirroredTask, Any], Awaitable[None]] | None = None

    # -- starting --------------------------------------------------------------------

    async def start(
        self,
        thread_id: str,
        text: str,
        ready: AbstractAsyncContextManager[Launch],
        *,
        sandboxed: bool,
        lasting: bool = False,
        timeout: float | None = None,
    ) -> Command:
        """Start *text* as *ready* prepares it, and leave it running."""
        if self.mirror.count_running() >= MOST_AT_ONCE:
            raise CannotStay(
                f"{MOST_AT_ONCE} things already run in the background. Wait for one to end, or "
                "stop one with tr_command_stop or cancel_async_task."
            )
        task_id = _ID + uuid.uuid4().hex
        self.launches.record(task_id, thread_id, lasting=lasting, command=True)
        record = self.launches.get(task_id)
        assert record is not None  # noqa: S101 — recorded on the line before
        output = await asyncio.to_thread(Output, self._folder / f"{task_id}.txt")
        command = Command(record, text, sandboxed, output)
        now = time.time()
        task = MirroredTask(
            task_id=task_id,
            agent_name="server" if lasting else "command",
            graph_id="",
            instruction=f"$ {text}",
            status="running",
            started_at=now,
            last_update_at=now,
            parent_thread_id=thread_id,
        )
        await self.mirror.upsert(task)
        self._all[task_id] = command
        started: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._driving[task_id] = asyncio.create_task(
            self._drive(command, ready, started, timeout), name=f"background-{task_id}"
        )
        try:
            await started
        except BaseException:
            await self.mirror.remove(task_id)
            self._all.pop(task_id, None)
            raise
        await self._tell(
            task, AsyncTaskStartedPayload(task_id, task.agent_name, task.instruction[:200], now)
        )
        return command

    async def _drive(
        self,
        command: Command,
        ready: AbstractAsyncContextManager[Launch],
        started: asyncio.Future[None],
        timeout: float | None,
    ) -> None:
        """Hold the sandbox open for as long as *command* runs, then say how it ended."""
        loop = asyncio.get_running_loop()
        ended: asyncio.Future[int] = loop.create_future()
        try:
            async with ready as launch:
                command.program = program = Program(
                    launch.argv,
                    cwd=launch.cwd,
                    env={**launch.env, "PYTHONUNBUFFERED": "1"},
                    on_output=lambda data: self._wrote(loop, command, data),
                    on_end=lambda code: _from_thread(loop, ended, code),
                    stop_leftovers=launch.stop_leftovers,
                    pass_fds=launch.pass_fds,
                )
                await asyncio.to_thread(program.start)
                note = self._folder / f"{command.record.task_id}.run"
                await asyncio.to_thread(_write_note, note, program)
                started.set_result(None)
                try:
                    moved = await self._look_after(command, launch, ended, timeout)
                    if ended.done():
                        command.exit_code = ended.result()
                        launch.finished = not command.stopped
                        text, _, _ = command.output.read(command.output.end - TAIL_CHARS * 4)
                        why = launch.explain(text, text, command.exit_code)
                        command.note = f"{command.note}\n{why}".strip()
                finally:
                    if not ended.done():
                        await asyncio.shield(asyncio.to_thread(program.stop))
                    with contextlib.suppress(OSError):
                        note.unlink()
            if moved := [*moved, *launch.notes]:
                command.note = f"{command.note}\n{_moved(moved)}".strip()
        except Exception as exc:
            if not started.done():
                started.set_exception(exc)
                return
            logger.exception("background command %d failed", command.number)
            command.note = f"{type(exc).__name__}: {exc}"
        finally:
            if not started.done():
                started.cancel()
            command.over.set()
            command.news.set()
        await self._ended(command)

    async def _look_after(
        self,
        command: Command,
        launch: Launch,
        ended: asyncio.Future[int],
        timeout: float | None,
    ) -> list[str]:
        """Wait for the end, telling its last line and keeping its folder in order."""
        begun = looked = time.monotonic()
        told, moved = "", []
        while not ended.done():
            await asyncio.wait({ended}, timeout=_TELL_SEC)
            now = time.monotonic()
            if (line := command.output.last_line()) != told:
                told = line
                await self._progress(command, line)
            if now - looked > _LOOK_SEC:
                looked = now
                moved += await asyncio.to_thread(launch.look_after)
            if timeout and now - begun > timeout and not ended.done():
                command.note = f"It was stopped after its limit of {timeout:.0f} seconds."
                assert command.program is not None  # noqa: S101 — it runs
                await asyncio.to_thread(command.program.stop)
        return moved

    def _wrote(self, loop: asyncio.AbstractEventLoop, command: Command, data: bytes) -> None:
        command.output.add(data)
        with contextlib.suppress(RuntimeError):  # the loop is gone: the program is closing
            loop.call_soon_threadsafe(command.news.set)

    # -- ending ----------------------------------------------------------------------

    async def _ended(self, command: Command) -> None:
        task_id = command.record.task_id
        self._driving.pop(task_id, None)
        ok = command.exit_code == 0
        status = "cancelled" if command.stopped else "success" if ok else "error"
        said = f"exit code {command.exit_code}"
        task = await self.mirror.set_status(
            task_id, status, summary=said, error=None if ok else f"{said}  {command.note}".strip()
        )
        if task is None:
            return
        await self._tell(
            task,
            AsyncTaskCompletedPayload(
                task_id, task.agent_name, ok, said, time.time() - task.started_at, time.time()
            ),
        )
        if self.on_end is not None and not command.stopped:
            try:
                await self.on_end(command, task)
            except Exception:
                logger.exception("bringing back command %d failed", command.number)

    async def stop(self, command: Command) -> bool:
        """Stop it and everything it started. ``False`` when it was over already."""
        if command.over.is_set() or command.program is None:
            return False
        command.stopped = True
        await asyncio.to_thread(command.program.stop)
        await command.over.wait()
        return True

    def stop_at_once(self) -> None:
        """Stop them all, for when this program is told to go (a closed terminal)."""
        for command in self._all.values():
            if command.program is not None and not command.over.is_set():
                command.program.stop()

    async def aclose(self) -> None:
        """The chat is over: stop them all and drop what they wrote."""
        self.on_end = self.emit = None
        await asyncio.gather(*(self.stop(c) for c in self._all.values()), return_exceptions=True)
        for command in self._all.values():
            await asyncio.to_thread(command.output.close)
        self._all.clear()
        if self._lock is not None:
            self._lock.release()
        await asyncio.to_thread(shutil.rmtree, self._folder, ignore_errors=True)

    # -- reading and typing ----------------------------------------------------------

    def find(self, thread_id: str, number: int) -> Command | None:
        """The chat's own command with that number."""
        for record in self.launches.of(thread_id):
            if record.number == number:
                return self._all.get(record.task_id)
        return None

    def of(self, thread_id: str) -> list[Command]:
        found = (self._all.get(r.task_id) for r in self.launches.of(thread_id))
        return [command for command in found if command is not None]

    def by_id(self, task_id: str) -> Command | None:
        return self._all.get(task_id)

    async def wait(self, command: Command, seconds: float, until: str = "") -> None:
        """Until it writes something new, or *until* appears in it, or it ends."""
        deadline = time.monotonic() + seconds
        while not command.over.is_set() and (left := deadline - time.monotonic()) > 0:
            command.news.clear()
            fresh, _, _ = command.output.read(command.seen)
            if until in fresh if until else fresh.strip():
                return
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(command.news.wait(), left)

    async def type(self, command: Command, text: str) -> bool:
        if command.program is None:
            return False
        return await asyncio.to_thread(command.program.type, text.encode())

    # -- telling ---------------------------------------------------------------------

    async def _progress(self, command: Command, line: str) -> None:
        task = self.mirror.get(command.record.task_id)
        if task is not None and line:
            await self._tell(
                task,
                AsyncTaskProgressPayload(
                    task.task_id, task.agent_name, "output", line[:200], time.time()
                ),
            )

    async def _tell(self, task: MirroredTask, payload: Any) -> None:
        if self.emit is None:
            return
        try:
            await self.emit(task, payload)
        except Exception:  # noqa: BLE001 — showing it must not end it
            logger.debug("telling about a background command failed", exc_info=True)


def _from_thread(loop: asyncio.AbstractEventLoop, ended: asyncio.Future[int], code: int) -> None:
    with contextlib.suppress(RuntimeError):
        loop.call_soon_threadsafe(lambda: ended.done() or ended.set_result(code))


def _moved(names: list[str]) -> str:
    return (
        f"[sandbox] {', '.join(dict.fromkeys(names))} runs in other programs later, so it was "
        "moved to the scratch folder. Write such a file with tr_write_file, which asks."
    )


def _write_note(path: Path, program: Program) -> None:
    note = {
        "pid": program.pid,
        "mark": program.mark,
        "born": born(program.pid),
    }
    path.write_text(json.dumps(note), encoding="utf-8")


def _move_in(everyones: Path) -> tuple[Path, FileLock]:
    """A folder for one chat, and the lock that says it is open. The system lets go of
    the lock when we end, however we end, so a later chat can tell whose folder is left."""
    folder = everyones / uuid.uuid4().hex
    lock = FileLock(folder / _OPEN)
    # One at a time, or another chat takes the folder for a left one before it is locked.
    door = FileLock(everyones / "door.lock")
    try:
        if door.acquire(timeout=_AT_THE_DOOR):
            stop_orphans(everyones)
        lock.acquire(blocking=False)
    except OSError:
        logger.warning("could not clear up %s", everyones, exc_info=True)
    finally:
        door.release()
    return folder, lock


def stop_orphans(everyones: Path) -> None:
    """Clear up after chats that were killed: stop what they left running, and drop what
    it wrote. Never raises: a chat has to open whatever is left here."""
    try:
        folders = [path for path in everyones.iterdir() if path.is_dir()]
    except OSError:
        return
    for folder in folders:
        lock = FileLock(folder / _OPEN)
        try:
            if not lock.acquire(blocking=False):
                continue  # its chat is open
        except OSError:
            continue
        for path in folder.glob(f"{_ID}*.run"):
            try:
                note = json.loads(path.read_text(encoding="utf-8"))
                stop_orphan(int(note["pid"]), str(note["mark"]), float(note["born"]))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        lock.release()
        # Windows does not delete a file somebody holds. The next chat tries again.
        shutil.rmtree(folder, ignore_errors=True)


__all__ = ["TAIL_CHARS", "CannotStay", "Command", "Commands", "Output", "plain", "stop_orphans"]
