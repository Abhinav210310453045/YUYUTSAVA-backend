"""mem_* tools: agent-facing search/save over the memory store.

Hidden behind the normal ``tool_search`` discovery flow (the ``mem_``
prefix is suppressed by ``ToolFilterPolicy``) — unlike ctx_*,
nothing in a tool result forces the model to need these immediately, and
the orchestrator prompt tells it they exist.
"""

from __future__ import annotations

import logging

from langchain_core.tools import BaseTool, tool

from yuyutsava.memory.store import VALID_KINDS, MemoryHit, MemoryStore

logger = logging.getLogger("yuyutsava.memory.tools")


def _ask_which(close: list[MemoryHit]) -> str:
    """Only a reader can tell a repeated fact from an updated one, so ask."""
    listed = "\n".join(f"- {h.memory_id}: {h.text[:600]}" for h in close)
    return (
        f"Not saved yet: you already have something like this.\n{listed}\n"
        "If one of these already says it, you are done. If yours is the newer version of one, "
        "call mem_save again with replaces=<that id>. If it is a separate fact, call mem_save "
        'again with replaces="none".'
    )


def make_memory_tools(store: MemoryStore) -> list[BaseTool]:
    """Build the mem_* tool pair bound to one memory store."""

    @tool
    async def mem_search(query: str, k: int = 5) -> str:
        """Search long-term memory for relevant past context.

        Memory holds summaries of past sessions, outcomes of completed
        tasks, and durable facts about the user/projects. Use it when a
        task references past work ("like last time", "the report we made")
        or when knowing prior outcomes would change your approach.

        Memories may be matched by the words in them, so put several words in
        ``query``: the important ones, plus other words the memory might use
        (for a gym: "gym fitness workout membership").
        """
        hits = await store.search(query, k=k)
        if not hits:
            return "no relevant memories found"
        lines = []
        for h in hits:
            score = f" (score {h.score:.2f})" if h.score else ""
            lines.append(f"- [{h.kind}]{score} {h.text[:600]}")
        return "\n".join(lines)

    @tool
    async def mem_save(
        text: str, kind: str = "fact", search_words: str = "", replaces: str = ""
    ) -> str:
        """Save a durable memory for future sessions.

        Use for facts worth remembering across tasks: user preferences and
        constraints, project conventions, decisions with lasting effect.
        Do NOT save transient task state — summaries handle that
        automatically.

        Args:
            text: The memory, one or two sentences.
            kind: One of fact, preference, task_outcome, summary.
            search_words: About 15 other words someone might look for this with
                that are not in ``text``: everyday synonyms, the broader
                category, what it is for. Same language as ``text``.
            replaces: Leave empty at first. If an older memory looks like this
                one you are shown it and asked; then pass its id to replace it,
                or "none" to keep both.
        """
        if kind not in VALID_KINDS:
            return f"invalid kind {kind!r}; use one of {', '.join(VALID_KINDS)}"
        if not replaces:
            close = await store.similar(text, kind)
            if any(h.text.strip() == text.strip() for h in close):
                return "already saved"
            if close:
                return _ask_which(close)
        old = replaces if replaces.strip().lower() != "none" else None
        memory_id = await store.add(kind=kind, text=text, search_words=search_words, replaces=old)
        return f"saved {memory_id}"

    return [mem_search, mem_save]
