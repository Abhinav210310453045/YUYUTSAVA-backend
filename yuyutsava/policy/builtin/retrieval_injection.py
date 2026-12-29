"""Inject retrieved memory, skills and preferences into the system prompt.

Each injector builds one block from the current task text — semantic memory,
matching skills, past conversation, user preferences, board notes — and the
blocks are appended to the system message once per turn.

Two properties the order depends on:

* **Injector order is fixed and meaningful.** The blocks land in the prompt in
  list order, and the prompt is a cached prefix, so reordering them costs cache
  hits on every provider that does prefix caching. The agent fingerprint records
  the chain for that reason.
* **An injector that fails is skipped and logged, not fatal.** Retrieval is an
  enhancement; a dead database connection must degrade the answer, not end the
  turn — but it must not vanish either.

Only fires when the last message is a human turn — there is nothing to retrieve
*for* mid-tool-loop, and re-running retrieval on every model call inside one turn
would both cost latency and churn the cached prefix.
"""

from __future__ import annotations

import logging
from collections.abc import Collection
from typing import Protocol, runtime_checkable

from yuyutsava.policy.base import Policy
from yuyutsava.policy.types import ModelCall

logger = logging.getLogger("yuyutsava.policy.builtin.retrieval_injection")


class Injector(Protocol):
    async def build_block(self, task_text: str) -> str: ...


@runtime_checkable
class HistoryInjector(Protocol):
    """Recalls the conversation's own turns, so it has to know which ones the
    call already carries."""

    async def build_history_block(self, task_text: str, in_view: Collection[str]) -> str: ...


class RetrievalInjectionPolicy(Policy):
    """Append top-k memory + skills blocks to the system message once per turn."""

    name = "RetrievalInjectionPolicy"

    def __init__(self, injectors: list[Injector | HistoryInjector | None]) -> None:
        super().__init__()
        self._injectors = [i for i in injectors if i is not None]

    async def revise_model_call(self, call: ModelCall) -> None:
        if not self._injectors or not call.latest_human_text:
            return
        blocks = await self._blocks(call)
        if not blocks:
            return
        # One joined block, not several — this reproduces the middleware's
        # single appended block exactly. The leading blank line separates the
        # injection from whatever the prompt already ended with, and is omitted
        # when there is no prompt to separate from: the middleware built a bare
        # `SystemMessage(content=addition)` in that case. Caught by
        # `NoSystemMessage` in test/policy/test_model_call_parity.py, which was
        # the only divergence across 9 policies × 7 request shapes.
        separator = "\n\n" if call.has_system_prompt else ""
        call.append_system_text(separator + "\n\n".join(blocks))

    async def _blocks(self, call: ModelCall) -> list[str]:
        text = call.latest_human_text
        out: list[str] = []
        for injector in self._injectors:
            try:
                if isinstance(injector, HistoryInjector):
                    block = await injector.build_history_block(text, call.message_ids)
                else:
                    block = await injector.build_block(text)
            except Exception:  # noqa: BLE001 — one injector must not cost the rest
                logger.warning(
                    "%s failed; its block is left out of this turn",
                    type(injector).__name__,
                    exc_info=True,
                )
                block = ""
            if block:
                out.append(block)
        return out


__all__ = ["HistoryInjector", "Injector", "RetrievalInjectionPolicy"]
