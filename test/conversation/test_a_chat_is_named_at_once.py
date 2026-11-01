"""A chat is listed from its first message, not from the end of its first answer.

Recent hides a chat with no title, and the title used to be set when the turn
finished. So a chat left running had no row to come back to, while the agent went
on working out of reach. It is named before anything slow happens: a first turn
builds the agent bundle, which can take seconds.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from yuyutsava.conversation.service import ConversationService


class _Store:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def touch(self, session_id: str, **fields: Any) -> None:
        self.calls.append(("touch", fields.get("task_preview")))

    async def set_title_if_empty(self, session_id: str, title: str) -> None:
        self.calls.append(("title", title))


class _Ticker:
    def __init__(self, store: _Store) -> None:
        self.store = store

    async def tick(self, steps: int) -> None:
        self.store.calls.append(("tick", steps))


def _service(store: _Store, *, title: str = "") -> ConversationService:
    async def bundle_is_slow() -> Any:
        store.calls.append(("bundle", None))
        raise RuntimeError("stop here: only what ran before the bundle matters")

    convo = ConversationService(
        store=store,
        session=SimpleNamespace(id="s1", thread_id="t1", title=title),
        workspace=Path("."),
        bundle_factory=bundle_is_slow,
        bookkeep=False,
    )
    convo._ticker = _Ticker(store)
    return convo


def _turn(convo: ConversationService, text: str, **kwargs: Any) -> None:
    async def go() -> None:
        try:
            await convo.run_turn(text, on_event=lambda _: None, **kwargs)
        except RuntimeError:
            pass

    asyncio.run(go())


def test_a_chat_is_named_before_the_slow_part_starts() -> None:
    store = _Store()
    _turn(_service(store), "fix the failing test")
    assert [name for name, _ in store.calls] == ["touch", "title", "bundle"]
    assert ("title", "fix the failing test") in store.calls


def test_a_named_chat_keeps_its_name_but_moves_up_the_list() -> None:
    store = _Store()
    _turn(_service(store, title="Earlier name"), "and another thing")
    assert ("touch", "and another thing") in store.calls
    assert not any(name == "title" for name, _ in store.calls)


def test_a_retry_says_nothing_new() -> None:
    store = _Store()
    _turn(_service(store), "", retry=True)
    assert [name for name, _ in store.calls] == ["bundle"]


def test_answering_a_parked_turn_says_nothing_new() -> None:
    store = _Store()
    _turn(_service(store), "", resume_value="yes")
    assert [name for name, _ in store.calls] == ["bundle"]
