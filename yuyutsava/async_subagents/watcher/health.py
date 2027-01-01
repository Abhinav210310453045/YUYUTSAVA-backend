"""The watcher: a loop, and who handles what it finds.

deepagents' ``AsyncSubAgentMiddleware`` starts background runs and lets the
master poll their status. It does not watch them for ``interrupt()`` events or
surface them to anyone, so a background subagent that needs a decision waits
forever. This closes that gap, and is the only thing in the system that does.

It owns two things and delegates the rest: the poll loop's lifetime, and the
routing of what a poll found. Routing is genuinely its own — deciding that an
"interrupted" verdict is the interrupt handler's and a "timeout" is the
reporter's is a statement about the parts, not work any one part does.

  :mod:`polling`     what changed on the host
  :mod:`interrupts`  asking a person, and resuming
  :mod:`terminal`    what a finished (or timed-out) run says, once
  :mod:`context`     the host, the mirror, and the state they share
  :mod:`parsing`     reading the shapes the Agent Protocol returns
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol

from langgraph_sdk import get_client

from yuyutsava.aio.tasks import cancel_and_reap
from yuyutsava.async_subagents.launch_index import LaunchIndex
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.async_subagents.watcher.context import (
    AskHandler,
    CompletionSink,
    EventSink,
    WatcherContext,
)
from yuyutsava.async_subagents.watcher.interrupts import InterruptHandler
from yuyutsava.async_subagents.watcher.polling import TaskPoller, Verdict
from yuyutsava.async_subagents.watcher.terminal import TerminalReporter
from yuyutsava.llm.quirks.retrying import add_wait_listener
from yuyutsava.llm.switch import MODEL_HEADER
from yuyutsava.ports.channels import AsyncTaskStartedPayload

logger = logging.getLogger("yuyutsava.async_subagents.watcher")

CancelOutcome = Literal["cancelled", "finished", "unknown"]
ContinueOutcome = Literal["started", "running", "unknown", "failed"]


#: How much of a command's output a task view shows: its end.
_SHOWN_BYTES = 200_000


def _as_transcript(command: Any) -> list[dict]:
    """A command as the one step it is, in the shape of a tool call and its result."""
    text, _, _ = command.output.read(command.output.end - _SHOWN_BYTES)
    ran = {"stdout": text, "stderr": command.note, "exit_code": command.exit_code or 0}
    return [
        {
            "role": "tool_call",
            "tool_name": "tr_execute",
            "tool_args": json.dumps({"command": command.text}, ensure_ascii=False),
            "text": "",
        },
        {
            "role": "tool_result",
            "tool_name": "tr_execute",
            "text": json.dumps({"status": "success", "result": ran}, ensure_ascii=False),
        },
    ]


class CommandTable(Protocol):
    """The background commands (``agents.task_runner.commands.Commands``)."""

    def by_id(self, task_id: str) -> Any | None: ...

    async def stop(self, command: Any) -> bool: ...

    async def aclose(self) -> None: ...


class AsyncTaskHealthWatcher:
    """Polls a background-subagent host and acts on what it reports."""

    def __init__(
        self,
        *,
        mirror: AsyncTaskMirror,
        host_url: str,
        ask_handler: AskHandler,
        event_sink: EventSink,
        agent_path_root: str = "orchestrator",
        poll_interval_sec: float = 1.5,
        per_task_timeout_sec: float = 3600.0,
        headers: dict[str, str] | None = None,
        completion_sink: CompletionSink | None = None,
        launch_index: LaunchIndex | None = None,
        commands: CommandTable | None = None,
        on_stopped: Callable[[MirroredTask], Awaitable[None]] | None = None,
    ) -> None:
        """*commands* are the background commands in the same mirror. They are no runs of
        the host's, but whoever shows, stops or reads a task asks here for either.
        *on_stopped* is told of a task the user stopped."""
        self._on_stopped = on_stopped
        self._commands = commands
        self._ctx = WatcherContext(
            mirror=mirror,
            ask=ask_handler,
            emit=event_sink,
            agent_path_root=agent_path_root,
            task_timeout=per_task_timeout_sec,
            completion_sink=completion_sink,
            launch_index=launch_index,
        )
        self._host_url = host_url
        self._headers = headers
        self._poll = poll_interval_sec
        self._poller = TaskPoller(self._ctx)
        self._interrupts = InterruptHandler(self._ctx)
        self._terminal = TerminalReporter(self._ctx)
        self._stop = asyncio.Event()
        self._loop_task: asyncio.Task | None = None
        self._stop_listening: Callable[[], None] = lambda: None
        #: Tasks waiting on a person, by task id. Each waits on its own: a question
        #: can stay unanswered for hours, and the others have to keep moving.
        self._asking: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if self._loop_task is not None:
            return
        self._ctx.client = get_client(url=self._host_url, headers=self._headers)
        self._stop.clear()
        self._stop_listening = add_wait_listener(self._ctx.note_wait)
        self._loop_task = asyncio.create_task(self._run_loop(), name="async-task-watcher")

    async def shutdown(self) -> None:
        if self._commands is not None:
            await self._commands.aclose()
        self._stop.set()
        self._stop_listening()
        if self._loop_task is not None:
            try:
                await asyncio.wait_for(self._loop_task, timeout=5.0)
            except asyncio.TimeoutError:
                await cancel_and_reap(self._loop_task, what="async task watcher loop")
            self._loop_task = None
        for asking in list(self._asking.values()):
            await cancel_and_reap(asking, what="background task question")
        # Best-effort: cancel every non-terminal run on the server.
        if self._ctx.client is not None:
            for t in self._ctx.mirror.list_non_terminal():
                await self._cancel_runs(t)
        await self._ctx.mirror.mark_all_cancelled(reason="daemon_shutdown")

    async def _cancel_runs(self, task: MirroredTask) -> None:
        """Ask the host to stop a task's runs. Best-effort: the mirror decides."""
        if not task.sub_thread_id:
            return
        try:
            runs = await self._ctx.client.runs.list(thread_id=task.sub_thread_id, limit=5)
            for r in runs or []:
                rid = r.get("run_id") if isinstance(r, dict) else getattr(r, "run_id", None)
                if not rid:
                    continue
                try:
                    await self._ctx.client.runs.cancel(thread_id=task.sub_thread_id, run_id=rid)
                except Exception:  # noqa: BLE001 — one run that won't stop doesn't stop the rest
                    logger.debug("cancelling run %s failed", rid, exc_info=True)
        except Exception:  # noqa: BLE001 — the caller marks the task whatever the host says
            logger.debug("listing runs on %s failed", task.sub_thread_id, exc_info=True)

    async def _run_loop(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    await self._cycle()
                except Exception:
                    logger.exception("watcher cycle failed")
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self._poll)
                except asyncio.TimeoutError:
                    pass
        finally:
            logger.debug("watcher loop exiting")

    async def _cycle(self) -> None:
        for task_id in self._ctx.launch_index.take_updated() if self._ctx.launch_index else []:
            await self._alone(task_id, self._has_more_to_do(task_id))
        for task, verdict in await self._poller.discover_new_threads():
            await self._alone(task.task_id, self._act(task, verdict))
        await self._poll_known_tasks()

    @staticmethod
    async def _alone(task_id: str, step: Awaitable[None]) -> None:
        """Take a step for one task; what goes wrong in it is no reason to skip the rest."""
        try:
            await step
        except Exception:
            logger.exception("looking after background task %s failed", task_id)

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------

    async def _poll_known_tasks(self) -> None:
        """Ask the poller about every live task, and act on what it says."""
        for task in self._ctx.mirror.list_non_terminal():
            if task.task_id not in self._asking:
                await self._alone(task.task_id, self._look_after(task))

    async def _look_after(self, task: MirroredTask) -> None:
        verdict = await self._poller.classify(task)
        if verdict is not None:
            await self._act(task, verdict)

    async def _act(self, task: MirroredTask, verdict: Verdict) -> None:
        if verdict.kind == "timeout":
            await self._terminal.enforce_timeout(task)
        elif verdict.kind == "interrupted":
            self._ask_aside(task, verdict)
        elif verdict.kind == "terminal":
            if verdict.status == "error" and verdict.thread is not None:
                # A run that errored on an orphaned tool_call leaves the
                # thread wedged: every later read fails validation. Patch
                # it with the thread already in hand, then report the
                # error normally.
                await self._terminal.heal_orphaned_tool_calls(task, verdict.thread)
            await self._terminal.report(task, verdict.run, verdict.status, verdict.thread)

    async def _has_more_to_do(self, task_id: str) -> None:
        """The agent gave a task new instructions. One that was finished runs again, and
        its new answer is brought back like the first."""
        task = self._ctx.mirror.get(task_id)
        if task is None:
            await self._ctx.mirror.expect_again(task_id)
        elif task.is_terminal():
            with contextlib.suppress(Exception):  # at worst its old steps are shown again
                await self._poller.skip_what_was_reported(task)
            await self._runs_again(task, await self._poller.latest_instruction(task) or "")

    async def _runs_again(self, task: MirroredTask, instruction: str = "") -> None:
        again = await self._ctx.mirror.start_again(task.task_id, instruction) or task
        await self._ctx.emit_task(
            again,
            AsyncTaskStartedPayload(
                task_id=again.task_id,
                agent_name=again.agent_name,
                instruction_preview=again.instruction[:200],
                ts=time.time(),
            ),
        )

    def _ask_aside(self, task: MirroredTask, verdict: Verdict) -> None:
        asking = asyncio.create_task(
            self._interrupts.handle(task, verdict.run_id, verdict.thread),
            name=f"background-question-{task.task_id}",
        )
        self._asking[task.task_id] = asking

        def done(finished: asyncio.Task) -> None:
            self._asking.pop(task.task_id, None)
            if not finished.cancelled() and finished.exception():
                logger.error("handling a question failed", exc_info=finished.exception())

        asking.add_done_callback(done)

    # ------------------------------------------------------------------
    # Asked of the watcher from outside
    # ------------------------------------------------------------------

    def tasks(self) -> list[MirroredTask]:
        """Every task the app can show, newest first."""
        return sorted(self._ctx.mirror.list_all(), key=lambda t: t.started_at, reverse=True)

    async def cancel_task(self, task_id: str) -> CancelOutcome:
        """Stop one task because the user asked to.

        Told first, so nothing wakes the master to report a task it needn't hear
        about, which could prompt it to start the task again. Cancelling a pending
        question clears its card on every surface.
        """
        task = self._ctx.mirror.get(task_id)
        if task is None:
            return "unknown"
        if task.is_terminal():
            return "finished"
        await self._ctx.mirror.mark_notified(task_id)
        command = self._commands.by_id(task_id) if self._commands is not None else None
        if command is not None:
            await self._commands.stop(command)
        else:
            asking = self._asking.get(task_id)
            if asking is not None:
                await cancel_and_reap(asking, what="background task question")
            await self._cancel_runs(task)
            await self._terminal.report(task, {}, "cancelled")
        if self._on_stopped is not None:
            await self._on_stopped(task)
        return "cancelled"

    async def continue_task(self, task_id: str, model: str = "") -> ContinueOutcome:
        """Run a task that stopped from where it stopped, on *model* if one is named.

        The host kept its thread, so the steps it finished are not done again. It is
        the same task: whoever asked for it is told when it ends, as the first time.
        """
        task = self._ctx.mirror.get(task_id)
        if task is None or not task.sub_thread_id:
            return "unknown"
        if not task.is_terminal():
            return "running"
        try:
            await self._poller.skip_what_was_reported(task)
            await self._ctx.client.runs.create(
                thread_id=task.sub_thread_id,
                assistant_id=task.graph_id,
                input=None,
                headers={MODEL_HEADER: model} if model else None,
                multitask_strategy="reject",
            )
        except Exception:  # noqa: BLE001 — told to the user, who can start it afresh
            logger.exception("could not continue background task %s", task_id)
            return "failed"
        await self._runs_again(task)
        return "started"

    async def resume_interrupt(self, task_id: str, interrupt_id: str | None, reply: str) -> bool:
        """Push a reply into a task parked on an interrupt. Returns success."""
        return await self._interrupts.resume(task_id, interrupt_id, reply)

    async def get_task_transcript(self, task_id: str) -> list[dict] | None:
        """The sub-thread's messages, or a command's output, for the per-task log view."""
        command = self._commands.by_id(task_id) if self._commands is not None else None
        if command is not None:
            return _as_transcript(command)
        return await self._poller.get_task_transcript(task_id)


__all__ = ["AsyncTaskHealthWatcher"]
