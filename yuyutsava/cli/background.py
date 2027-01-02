"""The background tasks of one terminal chat: what runs, what came back, what they ask.

The chat's agent starts them and stays free to talk. This object is what the rest of the
terminal asks about them: the side panel and the line above the prompt draw
:meth:`BackgroundWork.rows`, ``/tasks`` lists, shows and stops them, and the chat's loop
waits on :attr:`BackgroundWork.news` while nobody types.

People see the tasks numbered, in the order they were started. The host's ids are 36
characters that say nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from yuyutsava.agents.task_runner.commands import Command, Commands
from yuyutsava.ansi import DIM, RESET
from yuyutsava.async_subagents.launch_index import LaunchIndex, LaunchRecord
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.async_subagents.results import BackgroundResults
from yuyutsava.async_subagents.watcher import AsyncTaskHealthWatcher
from yuyutsava.cli.ask_prompt import AskView, prompt_for_ask
from yuyutsava.policy.builtin.inbox import Inbox
from yuyutsava.ports.channels import AskPrompt, AsyncTaskProgressPayload, ChannelEvent
from yuyutsava.text import humanize_duration

logger = logging.getLogger("yuyutsava.cli.background")

#: How often the host is asked. Someone is watching, so more often than the daemon does.
_POLL_SEC = 0.7
#: How many lines of a command's output `/tasks <number>` shows: the last ones.
_LINES = 200
#: And how many come with the news that it is over.
_SHOWN_LINES = 20
#: How long a finished task stays in the panel after the last of its group.
_KEEP_SEC = 90.0


@dataclass(frozen=True)
class TaskRow:
    """One task, as a person sees it."""

    number: int
    what: str
    #: ``running``, ``asking``, ``done``, ``failed`` or ``stopped``.
    state: str
    seconds: float
    #: The last thing it did, or why it stopped.
    doing: str = ""
    #: A command, not a subagent: what it wrote is output, not prose.
    is_command: bool = False

    @property
    def is_running(self) -> bool:
        return self.state in ("running", "asking")


@dataclass(frozen=True)
class Result:
    """A finished task's reply, for the transcript."""

    row: TaskRow
    reply: str


@dataclass
class _Question:
    view: AskView
    answer: asyncio.Future[str]


_STATES = {
    "success": "done",
    "error": "failed",
    "timeout": "failed",
    "cancelled": "stopped",
    "awaiting_user": "asking",
}


class BackgroundWork:
    """See the module. ``open`` it on a bundle whose host is this chat's own."""

    def __init__(
        self,
        mirror: AsyncTaskMirror,
        inbox: Inbox,
        *,
        thread: Callable[[], str] = lambda: "",
        store: Any | None = None,
        launches: LaunchIndex | None = None,
        commands: Commands | None = None,
    ) -> None:
        self.mirror = mirror
        self.inbox = inbox
        self.launches = launches or LaunchIndex()
        self.commands = commands
        if commands is not None:
            commands.on_end = self._command_ended
        #: The conversation on screen now: ``/new`` changes it.
        self.thread = thread
        #: Something to show or to ask while nobody types.
        self.news = asyncio.Event()
        #: Whether a question can be put on screen at any moment. In the scrolling chat
        #: the prompt has the keyboard, so there it waits for the loop.
        self.asks_at_once = False
        self.sink = BackgroundResults(
            mirror, self.launches, inbox, store=store, on_result=self._came_back
        )
        self.watcher: AsyncTaskHealthWatcher | None = None
        self._doing: dict[str, str] = {}
        self._results: deque[Result] = deque()
        self._questions: deque[_Question] = deque()

    @classmethod
    async def open(cls, bundle: Any) -> BackgroundWork:
        """Follow the tasks on *bundle*'s host until :meth:`aclose`."""
        work = cls(
            bundle.async_task_mirror,
            bundle.inbox,
            store=bundle.artifact_store,
            launches=bundle.launches,
            commands=bundle.commands,
        )
        work.watcher = AsyncTaskHealthWatcher(
            mirror=work.mirror,
            host_url=bundle.async_host_url,
            ask_handler=work.ask,
            event_sink=work.heard,
            agent_path_root="cli",
            poll_interval_sec=_POLL_SEC,
            completion_sink=work.sink,
            launch_index=work.launches,
            commands=work.commands,
        )
        await work.watcher.start()
        return work

    async def aclose(self) -> None:
        for question in self._questions:
            if not question.answer.done():
                question.answer.set_result("reject")
        self._questions.clear()
        if self.watcher is not None:
            with contextlib.suppress(Exception):
                await self.watcher.shutdown()

    # -- what the turn and the watcher tell -----------------------------------------

    def noticed(self, event: Any, *, thread_id: str) -> None:
        """A turn's event. One that says a task was started links it to the chat."""
        self.launches.heard(event, thread_id, "cli")

    async def heard(self, event: ChannelEvent) -> None:
        """The watcher's progress. How a task ended comes through the results."""
        payload = event.payload
        if isinstance(payload, AsyncTaskProgressPayload):
            self._doing[payload.task_id] = " ".join(payload.text.split())

    async def _command_ended(self, command: Command, task: MirroredTask) -> None:
        await self.sink.command_ended(task, command.exit_code, command.tail())

    def _came_back(self, record: LaunchRecord, task: MirroredTask, ok: bool, reply: str) -> None:
        if record.parent_thread_id == self.thread():
            row = self._row(record, task)
            self._results.append(Result(row, _last_lines(reply, row) if row.is_command else reply))
            self.news.set()

    async def ask(self, prompt: AskPrompt) -> str:
        """A task's question, answered by the person at the terminal."""
        view = AskView(
            title=prompt.title or "A background task has a question",
            body=prompt.body or "",
            options=prompt.options or [],
            agent_path=self._asker(prompt),
            ask_id="",
        )
        if self.asks_at_once:
            return await prompt_for_ask(view)
        question = _Question(view, asyncio.get_running_loop().create_future())
        self._questions.append(question)
        self.news.set()
        return await question.answer

    def _asker(self, prompt: AskPrompt) -> str:
        """Which task asks, in words."""
        record = self.launches.get(prompt.task_id or "")
        task = self.mirror.get(prompt.task_id or "")
        if record is None or task is None:
            return "a background task"
        return f"background task {record.number}: {_first_line(task.instruction)}"

    async def answer_questions(self) -> None:
        """Put the questions that waited for the prompt to be free."""
        while self._questions:
            question = self._questions.popleft()
            if question.answer.done():
                continue
            question.answer.set_result(await prompt_for_ask(question.view))

    def take_results(self) -> list[Result]:
        """What came back and is not in the transcript yet."""
        taken = list(self._results)
        self._results.clear()
        if not self._questions:
            self.news.clear()
        return taken

    # -- what the screen shows ------------------------------------------------------

    def _row(self, record: LaunchRecord, task: MirroredTask | None) -> TaskRow:
        if task is None:  # started a moment ago, the watcher looks again shortly
            return TaskRow(record.number, "starting", "running", time.time() - record.at)
        ended = task.completed_at or time.time()
        command = self.commands.by_id(task.task_id) if self.commands is not None else None
        last = command.output.last_line() if command is not None else ""
        doing = last or task.waiting or self._doing.get(task.task_id, "")
        if task.is_terminal():
            doing = _first_line(task.error or "") if task.status != "success" else ""
        elif task.status == "awaiting_user":
            doing = "waiting for your answer"
        return TaskRow(
            number=record.number,
            what=(_first_line(task.instruction) or task.agent_name)
            + (" (server)" if record.lasting else ""),
            state=_STATES.get(task.status, "running"),
            seconds=max(0.0, ended - task.started_at),
            doing=doing,
            is_command=command is not None,
        )

    def all_rows(self) -> list[TaskRow]:
        """Every task of this chat that is still in the list, oldest first."""
        return [self._row(record, task) for record, task in self._found()]

    def _found(self) -> list[tuple[LaunchRecord, MirroredTask | None]]:
        return [
            (record, self.mirror.get(record.task_id))
            for record in self.launches.of(self.thread())
            if not self.mirror.was_let_go(record.task_id)
        ]

    def rows(self) -> list[TaskRow]:
        """Those worth a place on screen: running, or finished with or after them."""
        found = self._found()
        live = {r.batch for r, task in found if task is None or not task.is_terminal()}
        recent = time.time() - _KEEP_SEC
        return [
            self._row(r, task)
            for r, task in found
            if r.batch in live or (task is not None and (task.completed_at or 0) > recent)
        ]

    def running(self) -> int:
        return sum(row.is_running for row in self.all_rows())

    def line(self) -> str:
        """The rows in one line, for where there is no panel; ``""`` with nothing to say."""
        rows = self.rows()
        running = sum(row.is_running for row in rows)
        if not rows:
            return ""
        done = len(rows) - running
        parts = [f"{running} working in the background"] if running else []
        parts += [f"{done} done"] if done else []
        return " · ".join([*parts, "/tasks"])

    # -- /tasks ---------------------------------------------------------------------

    async def command(self, args: tuple[str, ...]) -> list[str]:
        """``/tasks``, ``/tasks <number>`` and ``/tasks stop <number>``."""
        if not args:
            return self._listed()
        stop = args[0].lower() == "stop"
        number = args[1] if stop and len(args) == 2 else args[0] if len(args) == 1 else ""
        record = next(
            (r for r in self.launches.of(self.thread()) if str(r.number) == number.lstrip("#")),
            None,
        )
        if record is None:
            return [f"  {DIM}usage: /tasks, /tasks <number>, /tasks stop <number>{RESET}"]
        if self.mirror.was_let_go(record.task_id):
            return [f"  {DIM}Task {record.number} is over and no longer kept.{RESET}"]
        return await (self._stop(record) if stop else self._shown(record))

    def _listed(self) -> list[str]:
        rows = self.all_rows()
        if not rows:
            return [f"  {DIM}Nothing was started in the background in this chat.{RESET}"]
        lines = [described(row) for row in rows]
        lines.append(f"  {DIM}/tasks <number> shows one, /tasks stop <number> stops it{RESET}")
        return lines

    async def _stop(self, record: LaunchRecord) -> list[str]:
        task = self.mirror.get(record.task_id)
        outcome = await self.watcher.cancel_task(record.task_id) if self.watcher else "unknown"
        if outcome != "cancelled" or task is None:
            return [f"  {DIM}Task {record.number} is not running.{RESET}"]
        self.sink.stopped(record, task)
        return [f"  Stopped task {record.number}: {_first_line(task.instruction)}"]

    async def _shown(self, record: LaunchRecord) -> list[str]:
        task = self.mirror.get(record.task_id)
        row = self._row(record, task)
        lines = [described(row)]
        if task is None:
            return lines
        if row.is_command and self.commands is not None:
            wrote, _, _ = self.commands.by_id(record.task_id).output.read()
            return [*lines, "", *_indented("\n".join(wrote.splitlines()[-_LINES:]))]
        steps = await self.watcher.get_task_transcript(record.task_id) if self.watcher else None
        lines += ["", f"  {DIM}Asked to{RESET}", *_indented(task.instruction)]
        done = [_step(row) for row in steps or []]
        if done := [step for step in done if step]:
            lines += ["", f"  {DIM}What it did{RESET}", *(f"    {step}" for step in done)]
        if task.is_terminal():
            said = task.summary if task.status == "success" else task.error or task.status
            lines += ["", f"  {DIM}Result{RESET}", *_indented(said or "")]
        return lines


def described(row: TaskRow) -> str:
    """One task in one line."""
    tail = f"  {DIM}{row.doing}{RESET}" if row.doing else ""
    return (
        f"  {row.number}  {row.what}  {DIM}{row.state}, {humanize_duration(row.seconds)}"
        f"{RESET}{tail}"
    )


def _last_lines(output: str, row: TaskRow) -> str:
    """The end of a command's output for the transcript. An agent's reply is never cut;
    this is what a program printed, and there can be thousands of lines of it."""
    lines = output.splitlines()
    if len(lines) <= _SHOWN_LINES:
        return output
    end = "\n".join(lines[-_SHOWN_LINES:])
    return f"{lines[0]}\n… /tasks {row.number} shows more\n{end}"


def _step(row: dict[str, Any]) -> str:
    """One step of a task's transcript in a line, or ``""`` for what is not a step."""
    name = row.get("tool_name") if row.get("role") == "tool_call" else ""
    return _first_line(f"{name} {row.get('tool_args') or ''}") if name else ""


def _indented(text: str) -> list[str]:
    return [f"    {line}" for line in text.splitlines()]


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


__all__ = ["BackgroundWork", "Result", "TaskRow", "described"]
