"""A LangGraph host the watcher can be driven against, with no network.

The watcher's whole job is reconciling what a remote host says against what the
mirror believes, so a fake host is not a convenience — it is the only way to
reach the paths that matter: a run that reaches an interrupt boundary, a thread
wedged by an orphaned tool call, a run that errors with no detail anywhere.

Deliberately dumb. Every method returns what it was told to return, so a failing
test is a statement about the watcher.
"""

from __future__ import annotations

from typing import Any


class FakeThreads:
    def __init__(self, host: "FakeHost") -> None:
        self._h = host

    async def search(self, limit: int = 50) -> list[dict]:
        self._h.calls.append(("threads.search", limit))
        if self._h.fail_on == "threads.search":
            raise RuntimeError("search exploded")
        return [{"thread_id": tid} for tid in self._h.thread_ids]

    async def get(self, thread_id: str) -> dict:
        self._h.calls.append(("threads.get", thread_id))
        if self._h.fail_on == "threads.get":
            raise RuntimeError("get exploded")
        state = {"status": self._h.thread_status, "interrupts": self._h.interrupts}
        state.update(self._h.per_thread.get(thread_id, {}))
        return {
            "thread_id": thread_id,
            "status": state["status"],
            # The real host only copies values onto the thread when a run ends.
            "values": {"messages": [] if self._h.run_is_live() else list(self._h.messages)},
            "interrupts": state["interrupts"],
            "metadata": {},
            **({"error": self._h.thread_error} if self._h.thread_error else {}),
        }

    async def get_state(self, thread_id: str) -> dict:
        self._h.calls.append(("threads.get_state", thread_id))
        if self._h.fail_on == "threads.get_state":
            raise RuntimeError("get_state exploded")
        return {"values": {"messages": list(self._h.messages)}}

    async def update_state(self, thread_id: str, values: Any) -> None:
        self._h.calls.append(("threads.update_state", thread_id))
        if self._h.fail_on == "threads.update_state":
            raise RuntimeError("update_state exploded")
        self._h.patched.append(values)


class FakeRuns:
    def __init__(self, host: "FakeHost") -> None:
        self._h = host

    async def list(self, thread_id: str, limit: int = 1) -> list[dict]:
        self._h.calls.append(("runs.list", thread_id))
        if self._h.fail_on == "runs.list" or thread_id in self._h.unreadable:
            raise RuntimeError("list exploded")
        if thread_id in self._h.empty:
            return []
        return [
            {
                "run_id": self._h.run_id,
                "status": self._h.per_thread.get(thread_id, {}).get(
                    "run_status", self._h.run_status
                ),
                "assistant_id": self._h.assistant_id,
                **({"error": self._h.run_error} if self._h.run_error else {}),
                **({"kwargs": self._h.run_kwargs} if self._h.run_kwargs else {}),
            }
        ]

    async def get(self, thread_id: str, run_id: str) -> dict:
        self._h.calls.append(("runs.get", run_id))
        if self._h.fail_on == "runs.get":
            raise RuntimeError("run get exploded")
        return {
            "run_id": run_id,
            "status": self._h.run_status,
            "error": self._h.full_run_error,
            "kwargs": self._h.full_run_kwargs,
        }

    async def cancel(self, thread_id: str, run_id: str) -> None:
        self._h.calls.append(("runs.cancel", run_id))
        if self._h.fail_on == "runs.cancel":
            raise RuntimeError("cancel exploded")
        self._h.cancelled.append(run_id)

    async def create(self, **kwargs: Any) -> dict:
        self._h.calls.append(("runs.create", kwargs.get("thread_id")))
        if self._h.fail_on == "runs.create":
            raise RuntimeError("resume exploded")
        self._h.resumed.append(kwargs)
        return {"run_id": "r-resumed"}


class FakeHost:
    """One host, one thread, whatever state a test needs it in."""

    def __init__(self) -> None:
        self.threads = FakeThreads(self)
        self.runs = FakeRuns(self)
        self.thread_ids: list[str] = ["th-1"]
        self.run_id = "r1"
        self.run_status = "running"
        self.assistant_id = "file-organizer"
        self.run_error: Any = None
        self.full_run_error: Any = None
        #: How the last run ended, where the host keeps it now: on the thread.
        self.thread_error: Any = None
        self.thread_status = ""
        self.messages: list[dict] = [{"role": "assistant", "content": "done the thing"}]
        self.interrupts: dict[str, list[dict]] = {}
        #: What a run's listing carries, and what only the full run carries.
        self.run_kwargs: dict | None = None
        self.full_run_kwargs: dict | None = None
        #: Overrides for one thread: `run_status`, `status`, `interrupts`.
        self.per_thread: dict[str, dict] = {}
        #: Threads whose run has not been created yet, and threads that cannot be read.
        self.empty: set[str] = set()
        self.unreadable: set[str] = set()
        #: Name of a method that raises instead of working.
        self.fail_on: str | None = None
        # What the watcher did to us.
        self.calls: list[tuple] = []
        self.resumed: list[dict] = []
        self.cancelled: list[str] = []
        self.patched: list[Any] = []

    def run_is_live(self) -> bool:
        return self.run_status in ("pending", "running")

    def interrupt_with(self, *values: Any, ids: tuple[str, ...] = ()) -> None:
        """Park the thread on one or more interrupts."""
        self.run_status = "success"  # a run that reaches an interrupt ends cleanly
        self.thread_status = "interrupted"
        ids = ids or tuple(f"int-{i}" for i in range(len(values)))
        self.interrupts = {"node": [{"id": i, "value": v} for i, v in zip(ids, values)]}

    def called(self, name: str) -> int:
        return sum(1 for c in self.calls if c[0] == name)
