"""Maps a background subagent task back to the conversation that launched it.

deepagents' ``start_async_task`` creates the sub-thread with no parent metadata,
and the :class:`~yuyutsava.async_subagents.watcher.AsyncTaskHealthWatcher`
looks at the host from outside, so neither knows which master turn (or which
user-facing channel) spawned a given task.

Whoever runs the turn *does* know: it streams the ``start_async_task`` tool result,
which carries the new ``task_id``, and hands it to :meth:`LaunchIndex.heard`. The
watcher follows every task recorded here to its end, and the completion bridge
(:mod:`yuyutsava.daemon.bootstrap`) reads it to wake the master on the *original*
thread and route the reply back to the surface that started the work.

In-memory only (single process). Bounded LRU so a long-lived daemon can't grow
it without limit. Thread-safe (mirrors :class:`SessionOriginMap`'s locking) so
the async orchestrator loop and the async watcher can share one instance.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

# deepagents' start_async_task returns "Launched async subagent. task_id: <id>".
# We sniff the id out of the tool-result preview the orchestrator already streams.
_TASK_ID_RE = re.compile(r"task_id:\s*(\S+)")
_START_TOOL, _UPDATE_TOOL = "start_async_task", "update_async_task"


def parse_async_task_id(text: str | None) -> str | None:
    """Extract the ``task_id`` from a ``start_async_task`` tool result, or None."""
    if not text:
        return None
    m = _TASK_ID_RE.search(text)
    if not m:
        return None
    return m.group(1).strip().rstrip(".,)")


@dataclass(frozen=True)
class LaunchRecord:
    """One launch → conversation link."""

    task_id: str
    parent_thread_id: str
    origin: str | None = None  # originating channel name (e.g. "cli", "web")
    #: Which turn of that conversation started it. Tasks started in one turn belong
    #: together: the conversation is woken once, when the last of them is done.
    batch: int = 0
    #: Its place among that conversation's tasks, from 1. What the user calls it.
    number: int = 0
    #: A server or a watcher: not expected to end, so nothing waits for it.
    lasting: bool = False
    #: A command of ours, which the host knows nothing about.
    command: bool = False
    at: float = field(default_factory=time.time, compare=False)


class LaunchIndex:
    """Thread-safe, bounded ``task_id -> LaunchRecord`` map."""

    def __init__(self, *, max_entries: int = 1024) -> None:
        self._lock = threading.Lock()
        self._map: "OrderedDict[str, LaunchRecord]" = OrderedDict()
        self._counts: dict[str, int] = {}
        self._turns: dict[str, int] = {}
        #: Tasks that were given new instructions, until the watcher has looked at them.
        self._updated: list[str] = []
        self._max = max_entries

    def begin_turn(self, parent_thread_id: str) -> None:
        """A turn of that conversation starts: what it starts from now on is a new group."""
        with self._lock:
            self._turns[parent_thread_id] = self._turns.get(parent_thread_id, 0) + 1

    def heard(self, event: Any, parent_thread_id: str, origin: str | None = None) -> None:
        """An event of a turn: one that started a task, or gave one more to do, is noted."""
        if getattr(event, "kind", "") != "tool_result":
            return
        name = event.data.get("name")
        if name not in (_START_TOOL, _UPDATE_TOOL):
            return
        task_id = parse_async_task_id(event.data.get("full") or event.data.get("preview") or "")
        if task_id is None:
            return  # the tool says why it failed
        if name == _START_TOOL:
            self.record(task_id, parent_thread_id, origin)
        else:
            with self._lock:
                self._updated.append(task_id)

    def take_updated(self) -> list[str]:
        """The tasks that were given new instructions since the last look."""
        with self._lock:
            taken, self._updated = self._updated, []
            return taken

    def record(
        self,
        task_id: str,
        parent_thread_id: str,
        origin: str | None = None,
        *,
        lasting: bool = False,
        command: bool = False,
    ) -> None:
        if not task_id or not parent_thread_id:
            return
        with self._lock:
            if task_id in self._map:
                return  # one tool result can be seen twice, on a stream and its replay
            number = self._counts.get(parent_thread_id, 0) + 1
            self._counts[parent_thread_id] = number
            self._map[task_id] = LaunchRecord(
                task_id,
                parent_thread_id,
                origin,
                self._turns.get(parent_thread_id, 0),
                number,
                lasting,
                command,
            )
            self._map.move_to_end(task_id)
            while len(self._map) > self._max:
                self._map.popitem(last=False)

    def get(self, task_id: str) -> LaunchRecord | None:
        if not task_id:
            return None
        with self._lock:
            return self._map.get(task_id)

    def all(self) -> list[LaunchRecord]:
        with self._lock:
            return list(self._map.values())

    def of(self, parent_thread_id: str, batch: int | None = None) -> list[LaunchRecord]:
        """The tasks one conversation started, oldest first; one turn's with *batch*."""
        with self._lock:
            return [
                record
                for record in self._map.values()
                if record.parent_thread_id == parent_thread_id
                and (batch is None or record.batch == batch)
            ]
