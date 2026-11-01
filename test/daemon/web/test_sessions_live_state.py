"""``GET /sessions`` says what each chat is doing, so Recent can show it.

A chat left running has to be findable again: the list reports a turn running on
it, and an agent waiting on an answer. Asks are read from the registry rather than
the run, because an ask outlives a daemon restart and the run that raised it does
not. Both are facts of this moment, so they come from the live objects, not the row.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from yuyutsava.daemon.web.routers.sessions import _with_live_state
from yuyutsava.daemon.web.schemas.session import SessionOut
from yuyutsava.storage.models import Session


def _row(thread_id: str) -> SessionOut:
    return SessionOut.from_session(
        Session(
            id=f"s-{thread_id}",
            thread_id=thread_id,
            workspace=Path("/tmp"),
            status="idle",
            created_at=0.0,
            updated_at=0.0,
            message_count=0,
            memory_files_count=0,
            db_row_bytes=0,
            task_preview="",
            schema_version=1,
        )
    )


def _request(*, running: tuple[str, ...] = (), asks: tuple[str, ...] = (), wired: bool = True):
    state = SimpleNamespace()
    if wired:
        state.conversation_manager = SimpleNamespace(
            turns=SimpleNamespace(active=lambda t: object() if t in running else None)
        )
        state.ask_registry = SimpleNamespace(pending=lambda: [{"thread_id": t} for t in asks])
    return SimpleNamespace(app=SimpleNamespace(state=state))


def test_a_running_chat_says_so() -> None:
    a, b = _with_live_state(_request(running=("a",)), [_row("a"), _row("b")])
    assert (a.running, b.running) == (True, False)


def test_a_chat_waiting_on_an_answer_says_so() -> None:
    a, b = _with_live_state(_request(asks=("b",)), [_row("a"), _row("b")])
    assert (a.needs_you, b.needs_you) == (False, True)


def test_the_two_are_separate_facts() -> None:
    [a] = _with_live_state(_request(running=("a",), asks=("a",)), [_row("a")])
    assert (a.running, a.needs_you) == (True, True)


def test_a_host_with_neither_registry_reports_nothing_running() -> None:
    [a] = _with_live_state(_request(wired=False), [_row("a")])
    assert (a.running, a.needs_you) == (False, False)
