"""Watching a host and saying what changed, without deciding what to do.

Discovery and ingestion are here because they are observations: threads appear
on the host, and the ones still running become mirrored tasks. So is progress
reporting, which is the same act at a finer grain — what has this task done
since the last cycle.

:meth:`TaskPoller.classify` deliberately *reports* rather than acts. A run that
has stopped may mean four different things, and telling them apart needs the
run and the thread together: ``interrupt()`` leaves the run reading ``success``
(it reached an interrupt boundary cleanly) while the thread reads
``interrupted``, so a poller that only looked at the run would report a
completed task that is really waiting for a person. Which unit handles the
verdict is the watcher's decision, not this one's.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from yuyutsava.async_subagents.launch_index import LaunchRecord
from yuyutsava.async_subagents.mirror import MirroredTask
from yuyutsava.async_subagents.watcher import parsing
from yuyutsava.async_subagents.watcher.context import WatcherContext
from yuyutsava.ports.channels import AsyncTaskProgressPayload, AsyncTaskStartedPayload

logger = logging.getLogger("yuyutsava.async_subagents.watcher")

#: Polls to wait for an unlinked thread's launch record: about 4.5s at the default rate.
LINK_ATTEMPTS = 3
#: A task is started in two steps, its thread and then its run. Without the second after
#: this long, there will be none.
NEVER_STARTED_SEC = 60.0


@dataclass(frozen=True)
class Verdict:
    """What a poll found, for the watcher to route."""

    kind: str  # "timeout" | "interrupted" | "terminal"
    run: dict | None = None
    run_id: str | None = None
    status: str = ""
    thread: Any | None = None


class TaskPoller:
    """Finds new tasks, and reports what changed about the ones it knows."""

    def __init__(self, ctx: WatcherContext) -> None:
        self._ctx = ctx
        #: Whether what the host already had when the watcher started has been seen.
        self._caught_up = False

    async def discover_new_threads(self) -> list[tuple[MirroredTask, Verdict]]:
        """Mirror what runs on the host and is not mirrored yet.

        Every task a chat started is looked up by its own id until it is found: the
        host's list can show a thread before its run is there, and shows only the newest.
        The list is for what runs there without a chat. Returns the started tasks that
        turned out to have no run at all, for the watcher to report.
        """
        assert self._ctx.client is not None
        lost = []
        for record in self._ctx.launch_index.all() if self._ctx.launch_index else []:
            if record.command or self._is_known(record.task_id):
                continue
            try:
                task = await self._follow(record)
            except Exception:  # noqa: BLE001 — the next cycle looks again, and others wait
                logger.warning("could not follow task %s", record.task_id, exc_info=True)
                continue
            if task is not None:
                never = {"error": "it never started: the host has no run for it"}
                lost.append((task, Verdict(kind="terminal", run=never, status="error")))
        try:
            threads = await self._ctx.client.threads.search(limit=50)
        except Exception:
            logger.debug("threads.search failed (continuing)", exc_info=True)
            return lost
        for th in threads or []:
            tid = parsing.extract_thread_id(th)
            if tid and tid not in self._ctx.known_threads and not self._is_launched(tid):
                await self._ingest_unlinked(tid)
        self._caught_up = True
        return lost

    def _is_known(self, task_id: str) -> bool:
        mirror = self._ctx.mirror
        return mirror.get(task_id) is not None or mirror.was_let_go(task_id)

    def _is_launched(self, task_id: str) -> bool:
        index = self._ctx.launch_index
        return index is not None and index.get(task_id) is not None

    async def _follow(self, record: LaunchRecord) -> MirroredTask | None:
        """Mirror a task a chat started, once its run is there. One that is over already
        is mirrored as running, and this cycle's poll reports how it ended. Returned only
        when it has to be given up: no run will come for it."""
        runs = await self._runs_of(record.task_id)
        age = time.time() - record.at
        if runs:
            await self._mirror(record.task_id, runs[0], record)
        elif (runs is not None and age >= NEVER_STARTED_SEC) or age > self._ctx.task_timeout:
            return await self._mirror(record.task_id, {}, record)
        return None

    async def _ingest_unlinked(self, thread_id: str) -> None:
        """Look at a thread no chat is known to have started.

        It can be one whose chat has not said so yet, and then it is followed as soon as
        it has. What is over is not announced: it ended in an earlier session, or its
        chat will still say so.
        """
        runs = await self._runs_of(thread_id)
        over = bool(runs) and parsing.first_run_status(runs) not in parsing.NON_TERMINAL
        if over and not self._caught_up:
            self._ctx.known_threads.add(thread_id)
        elif (not runs or self._ctx.launch_index is not None) and self._look_again(thread_id):
            return
        else:
            self._ctx.known_threads.add(thread_id)
            if runs and not over:
                await self._mirror(thread_id, runs[0], None)

    async def _runs_of(self, thread_id: str) -> list[dict] | None:
        """A thread's runs, newest first; ``None`` when the host did not say."""
        assert self._ctx.client is not None
        try:
            runs = await self._ctx.client.runs.list(thread_id=thread_id, limit=5)
        except Exception:  # noqa: BLE001 — the next cycle asks again
            logger.debug("listing runs on %s failed", thread_id, exc_info=True)
            return None
        return [r if isinstance(r, dict) else r.__dict__ for r in runs or []]

    async def _mirror(self, thread_id: str, run: dict, record: LaunchRecord | None) -> MirroredTask:
        """Put a task in the mirror and say that it started.

        Its id is the thread's (deepagents' convention, see its async_subagents.py). The
        run does not name its agent: thread metadata may, and the run's graph id does
        ("general-purpose"), which is better than an opaque label.
        """
        agent_name = (
            (await self._guess_agent_name(thread_id) if run else None)
            or parsing.clean_agent_name(run.get("assistant_id"))
            or "background task"
        )
        instruction = parsing.run_instruction(run)
        if run.get("run_id") and not instruction:
            instruction = await self._fetch_instruction(thread_id, run["run_id"])
        now = time.time()
        status = run.get("status") or ""
        task = MirroredTask(
            task_id=thread_id,
            agent_name=agent_name,
            graph_id=run.get("assistant_id") or "",
            instruction=instruction,
            status=status if status in parsing.NON_TERMINAL else "running",
            started_at=record.at if record else now,
            last_update_at=now,
            sub_thread_id=thread_id,
            parent_thread_id=record.parent_thread_id if record else None,
            origin=record.origin if record else None,
        )
        await self._ctx.mirror.upsert(task)
        await self._ctx.emit_task(
            task,
            AsyncTaskStartedPayload(
                task_id=thread_id,
                agent_name=agent_name,
                instruction_preview=instruction[:200],
                ts=now,
            ),
        )
        return task

    def _look_again(self, thread_id: str) -> bool:
        """Whether to leave an unlinked thread for another cycle, a few at most: one
        started outside any chat has no record to wait for."""
        tries = self._ctx.link_attempts.get(thread_id, 0)
        if tries >= LINK_ATTEMPTS:
            self._ctx.link_attempts.pop(thread_id, None)
            return False
        self._ctx.link_attempts[thread_id] = tries + 1
        return True

    async def latest_instruction(self, task: MirroredTask) -> str | None:
        """What a task was told last, ``""`` if that is unknown, or ``None`` when the
        host did not answer."""
        runs = await self._runs_of(task.sub_thread_id or "")
        return None if runs is None else parsing.run_instruction(runs[0]) if runs else ""

    async def _fetch_instruction(self, thread_id: str, run_id: str) -> str:
        """The instruction from the full run, for when the listing left it out."""
        try:
            assert self._ctx.client is not None
            run = await self._ctx.client.runs.get(thread_id=thread_id, run_id=run_id)
        except Exception:  # noqa: BLE001 — the task still runs; it just has no description
            logger.debug("reading run %s failed", run_id, exc_info=True)
            return ""
        return parsing.run_instruction(run if isinstance(run, dict) else run.__dict__)

    async def _guess_agent_name(self, thread_id: str) -> str | None:
        # Try thread metadata first; some workflows stash agent name there.
        try:
            assert self._ctx.client is not None
            th = await self._ctx.client.threads.get(thread_id=thread_id)
            md = th.get("metadata") if isinstance(th, dict) else getattr(th, "metadata", None)
            if isinstance(md, dict):
                hint = md.get("agent_name") or md.get("assistant_name")
                if hint:
                    return str(hint)
        except Exception:  # noqa: BLE001 — a name is a nicety; the caller has a fallback
            logger.debug("reading metadata of thread %s failed", thread_id, exc_info=True)
        return None

    async def _live_values(self, thread_id: str) -> Any:
        """A sub-thread's messages as they stand now.

        Read from the state, which moves with every step. ``threads.get`` carries
        ``values`` too, but the host only fills them in when a run ends, so a
        running task looked empty until it had finished.
        """
        assert self._ctx.client is not None
        state = await self._ctx.client.threads.get_state(thread_id=thread_id)
        return state.get("values") if isinstance(state, dict) else getattr(state, "values", None)

    async def report_wait(self, task: MirroredTask) -> None:
        """Say that the task is waiting for its model, once per reason."""
        why = self._ctx.waits.pop(task.task_id, "")
        if not why or why == task.waiting:
            return
        await self._ctx.mirror.set_waiting(task.task_id, why)
        await self._report(task, "waiting", why)

    async def _report(self, task: MirroredTask, kind_hint: str, text: str) -> None:
        await self._ctx.emit_task(
            task,
            AsyncTaskProgressPayload(
                task_id=task.task_id,
                agent_name=task.agent_name,
                kind_hint=kind_hint,
                text=text,
                ts=time.time(),
            ),
        )

    async def emit_progress(self, task: MirroredTask) -> None:
        """Stream any new subagent steps as ``AsyncTaskProgressPayload`` events.

        Polls the sub-thread's message history and emits one progress event per
        new tool call / assistant-text step since the last cycle, so background
        subagents report step-by-step through the same channel the foreground
        task uses. Best-effort: failures are logged and skipped.
        """
        assert self._ctx.client is not None
        if not task.sub_thread_id:
            return
        try:
            values = await self._live_values(task.sub_thread_id)
        except Exception:
            logger.debug("reading progress failed for %s", task.task_id, exc_info=True)
            return
        seen = self._ctx.progress_seen.get(task.task_id, 0)
        steps, total = parsing.new_progress_steps(values, seen)
        if total == seen:
            return
        self._ctx.progress_seen[task.task_id] = total
        if task.waiting:
            await self._ctx.mirror.set_waiting(task.task_id, "")
        for kind_hint, text in steps:
            await self._report(task, kind_hint, text)

    async def skip_what_was_reported(self, task: MirroredTask) -> None:
        """Count the steps already on the task's thread as told, before it runs again."""
        values = await self._live_values(task.sub_thread_id or "")
        _steps, self._ctx.progress_seen[task.task_id] = parsing.new_progress_steps(values, 0)

    async def get_task_transcript(self, task_id: str) -> list[dict] | None:
        """Return a background task's full message transcript, or None.

        Looks up the task in the mirror, fetches its sub-thread state from the
        langgraph host, and flattens ``messages`` into UI-friendly rows. Returns
        ``None`` when the task is unknown; ``[]`` when it has no messages yet.
        """
        if self._ctx.client is None:
            return None
        task = self._ctx.mirror.get(task_id)
        if task is None or not task.sub_thread_id:
            return None
        try:
            values = await self._live_values(task.sub_thread_id)
        except Exception:
            logger.debug("reading the transcript failed for %s", task_id, exc_info=True)
            return []
        return parsing.transcript_rows(values)

    async def classify(self, task: MirroredTask) -> Verdict | None:
        """What this task needs, or ``None`` when it needs nothing.

        A still-running task is handled here — its status is recorded and its
        new steps reported — because neither is a decision. Everything that is
        goes back to the caller as a verdict.
        """
        if not task.sub_thread_id:
            return None
        if (time.time() - task.started_at) > self._ctx.task_timeout:
            return Verdict(kind="timeout")
        run = await self._latest_run(task)
        if run is None:
            return None
        run_status = run.get("status") or task.status
        if run_status in parsing.NON_TERMINAL:
            if task.status != run_status:
                await self._ctx.mirror.set_status(task.task_id, run_status)
            await self.report_wait(task)
            await self.emit_progress(task)
            return None

        # The run stopped. Only the thread says whether that is an outcome or a
        # pause, so it has to be fetched before the verdict is made.
        try:
            thread = await self._ctx.client.threads.get(thread_id=task.sub_thread_id)
        except Exception:
            logger.debug("threads.get failed for %s", task.task_id, exc_info=True)
            return None
        thread_status = (
            thread.get("status") if isinstance(thread, dict) else getattr(thread, "status", None)
        ) or ""
        if thread_status == "interrupted":
            return Verdict(kind="interrupted", run_id=run.get("run_id"), thread=thread)
        # `runs.cancel` leaves the run `interrupted`, which is no pause: nothing
        # will ever resume it.
        if run_status == "interrupted":
            return Verdict(kind="terminal", run=run, status="cancelled", thread=thread)
        if run_status in parsing.TERMINAL_STATUSES or run_status in ("success", "error"):
            return Verdict(kind="terminal", run=run, status=run_status, thread=thread)

        # Unknown status: record it and look again next cycle.
        await self._ctx.mirror.set_status(task.task_id, run_status)
        return None

    async def _latest_run(self, task: MirroredTask) -> dict | None:
        """The task's most recent run as a dict, or ``None`` if unreadable."""
        try:
            runs = await self._ctx.client.runs.list(thread_id=task.sub_thread_id, limit=1)
        except Exception:
            logger.debug("runs.list failed for %s", task.task_id, exc_info=True)
            return None
        if not runs:
            return None
        return runs[0] if isinstance(runs[0], dict) else runs[0].__dict__


__all__ = ["TaskPoller", "Verdict"]
