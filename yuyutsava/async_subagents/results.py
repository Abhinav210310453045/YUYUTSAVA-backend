"""Bringing what a background task found back to the conversation that asked for it.

Every finished task is put in that conversation's inbox, whole. The conversation is woken
once per group: tasks started in the same turn belong together, and each wake-up is a
model call over the whole conversation. Until then a result waits, and goes along with
whatever the user says next.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from typing import Any

from langchain_core.messages import HumanMessage

from yuyutsava.async_subagents.launch_index import LaunchIndex, LaunchRecord
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.policy.builtin.inbox import Arrival, Inbox
from yuyutsava.text import internal_kwargs

logger = logging.getLogger("yuyutsava.async_subagents.results")

#: Longer than this, a reply is stored and read in parts: about what one ``ctx_`` read
#: gives back, and far more than a person reads in a chat.
WHOLE_CHARS = 40_000
_HEAD_CHARS = 8_000

#: How the note opens. The user never wrote it, and the model must not think so.
MARK = "[background task]"


# Trailer a background subagent appends to its summary listing showable
# artifact ids (see the tinker subagent prompt): "ARTIFACTS: id1, id2".
_ARTIFACTS_TRAILER = re.compile(r"(?im)^\s*ARTIFACTS:\s*(.+?)\s*$")


def artifact_ids(summary: str) -> list[str]:
    """Extract artifact ids from a subagent summary's ARTIFACTS trailer.

    Returns them in order, de-duplicated; empty when the trailer is absent.
    Tolerant of comma/space separators and surrounding punctuation.
    """
    if not summary:
        return []
    ids: list[str] = []
    for m in _ARTIFACTS_TRAILER.finditer(summary):
        for tok in re.split(r"[,\s]+", m.group(1)):
            tok = tok.strip().strip(".,;")
            if tok and tok not in ids:
                ids.append(tok)
    return ids


class BackgroundResults:
    """What the watcher calls when a task is done; see the module."""

    def __init__(
        self,
        mirror: AsyncTaskMirror,
        launches: LaunchIndex,
        inbox: Inbox,
        *,
        store: Any | None = None,
        on_result: Callable[[LaunchRecord, MirroredTask, bool, str], None] | None = None,
    ) -> None:
        self._mirror = mirror
        self._launches = launches
        self._inbox = inbox
        self._store = store
        #: Shows the result to the person, who need not wait for the group.
        self._on_result = on_result
        #: Tasks whose news is in an inbox.
        self._brought: set[str] = set()

    async def __call__(self, task: MirroredTask, ok: bool, reply: str) -> None:
        record = self._launches.get(task.task_id)
        if record is None:
            return
        how = "finished" if ok else f"did not finish ({task.status})"
        lines = [
            f"{MARK} Task {record.number} {how}. This is from YUYUTSAVA, not from the user.",
            f"What you asked it to do: {task.instruction}",
            f"Its task_id, only for your tools: {task.task_id}",
            "Its reply:" if ok else "What went wrong:",
            await self._whole(record.parent_thread_id, reply),
        ]
        if shown := artifact_ids(reply) if ok else []:
            lines.append(
                f"It made something to show: {', '.join(shown)}. Put what matters on screen with "
                "artifact_show(<id>) before you write your reply."
            )
        await self._bring(record, task, ok, reply, lines)

    async def command_ended(self, task: MirroredTask, exit_code: int | None, output: str) -> None:
        """A command in the background is over; *output* is the end of what it wrote."""
        record = self._launches.get(task.task_id)
        if record is None:
            return
        ok = exit_code == 0
        lines = [
            f"{MARK} Command {record.number} ended with exit code {exit_code}. This is from "
            "YUYUTSAVA, not from the user.",
            task.instruction,
        ]
        if record.lasting:
            lines.append("It was meant to keep running, so look at why it ended.")
        lines += ["The end of its output:", output or "(it wrote nothing)"]
        lines.append(f"All of it: tr_command_output({record.number}, everything=true)")
        await self._bring(record, task, ok, f"exit code {exit_code}\n\n{output}", lines)

    async def _bring(
        self, record: LaunchRecord, task: MirroredTask, ok: bool, shown: str, lines: list[str]
    ) -> None:
        """Show it to the person, and put it in the conversation's inbox."""
        if self._on_result is not None:
            try:
                self._on_result(record, task, ok, shown)
            except Exception:  # noqa: BLE001 — the agent hears it whatever the screen does
                logger.warning("showing a background result failed", exc_info=True)
        # No await from here to the inbox: two that end together must see each other.
        self._brought.add(task.task_id)
        running, due = self._others(record)
        if not ok:
            lines.append(
                "Start it again only if a second try can work. Otherwise tell the user what "
                "went wrong."
            )
        if running:
            names = ", ".join(str(n) for n in sorted(running))
            lines.append(f"Still running, started together with it: task {names}.")
        elif due:
            lines.append("What you started together with it is over too. You hear of it next.")
        else:
            lines.append(
                "Nothing you started together with it is still running. Go on with what the "
                "user asked for, and tell them what came out of it."
            )
        self._inbox.put(
            record.parent_thread_id,
            Arrival(_note("\n\n".join(lines)), wakes=record.lasting or not (running or due)),
        )
        await self._mirror.mark_notified(task.task_id)

    def stopped(self, record: LaunchRecord, task: MirroredTask) -> None:
        """The user stopped a task. The agent hears it, but it is no reason to wake it,
        unless the others of its group are done and were only waiting for this one."""
        thread_id = record.parent_thread_id
        others = any(not a.said for a in self._inbox.waiting(thread_id))
        self._inbox.put(
            thread_id,
            Arrival(
                _note(
                    f"{MARK} The user stopped task {record.number}, which you asked to: "
                    f"{task.instruction}\n\nDo not start it again unless they ask you to."
                ),
                wakes=others and not any(self._others(record)),
            ),
        )

    def _others(self, record: LaunchRecord) -> tuple[list[int], list[int]]:
        """Of the same group: the numbers of the tasks that are to end and have not, and
        of those that have, but whose news is still on its way here."""
        running, due = [], []
        for other in self._launches.of(record.parent_thread_id, record.batch):
            if other.lasting or other.task_id == record.task_id:
                continue
            if self._mirror.was_let_go(other.task_id):
                continue
            task = self._mirror.get(other.task_id)
            # One the watcher has not seen yet was started a moment ago.
            if task is None or not task.is_terminal():
                running.append(other.number)
            elif (
                task.status != "cancelled"
                and not task.notified
                and (other.task_id not in self._brought)
            ):
                due.append(other.number)
        return running, due

    async def _whole(self, thread_id: str, reply: str) -> str:
        if len(reply) <= WHOLE_CHARS or self._store is None:
            return reply
        try:
            kept = await self._store.put(thread_id, "background_task", reply)
        except Exception:  # noqa: BLE001 — too much text is better than none
            logger.warning("storing a long background reply failed", exc_info=True)
            return reply
        return (
            f"{reply[:_HEAD_CHARS]}\n\n[This is the first part of {len(reply):,} characters. "
            f'Read the rest with ctx_fetch_artifact("{kept}").]'
        )


def _note(text: str) -> HumanMessage:
    """A message from us, which the history views leave out."""
    return HumanMessage(
        text, id=str(uuid.uuid4()), additional_kwargs=internal_kwargs("a background task")
    )


__all__ = ["MARK", "WHOLE_CHARS", "BackgroundResults"]
