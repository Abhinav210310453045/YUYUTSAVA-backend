"""Compaction middleware: summarize old turns when context nears the budget.

Extends ``langchain.agents.middleware.SummarizationMiddleware`` (which owns
the hard parts: safe cut-points that never split an AIMessage from its
ToolMessages, token counting with reported-usage scaling, state rewrite via
``RemoveMessage(REMOVE_ALL_MESSAGES)`` so the *checkpoint itself* compacts).

What this subclass adds:

- **Pinning** — the leading Human/System messages (the original task) are
  excluded from summarization and re-emitted at the head of the rewritten
  state, so the model never loses the session intent verbatim.
- **Persistence** — every produced summary is appended to
  :class:`~yuyutsava.context.summary_store.ThreadSummaryStore` and, when
  semantic memory is enabled, embedded as a ``kind="summary"`` memory.
- **Resume injection** — ``abefore_agent`` re-injects the latest persisted
  summary when a thread resumes with an empty history (checkpoints swept or
  daemon crashed between sweep and resume).
- **No summary, no eviction** — LangChain's summarizer turns a failed call into the
  text "Error generating summary: …" and puts that in place of the conversation.
  Here a summary the Summaries model can't write is written by the model the turn
  runs on, and when neither can, the messages stay and the next call tries again.
- **Structured summary prompt** — five fixed sections so a third compaction
  cycle still carries intent, decisions, and the next step.
- **Overflow fallback** — a call the provider refuses as too long for the
  window is summarized and retried once, and the thread compacts before its
  next call. This was deepagents' summarizer's job, which this system excludes
  so that one compactor, steering under the model the turn actually runs on,
  owns summarization (design rule 12).

Absolute-token trigger (``("tokens", N)`` with N from
:class:`ContextSettings`) is used instead of ``("fraction", …)`` because the
fraction form requires model-profile data that Groq/Ollama/OpenRouter
models don't reliably ship.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import Any

from langchain.agents.middleware import SummarizationMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    get_buffer_string,
)
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from yuyutsava.context.config import ContextSettings
from yuyutsava.context.meter import note_compaction
from yuyutsava.context.summary_store import ThreadSummaryStore
from yuyutsava.context.tokens import without_thinking
from yuyutsava.llm.failures import readable_failure
from yuyutsava.llm.overflow import is_context_overflow
from yuyutsava.llm.quirks.attached_files import file_tokens, file_tokens_released
from yuyutsava.llm.quirks.retrying import QUICK, patience
from yuyutsava.run_context import thread_id_from_runtime
from yuyutsava.text import thinking_count

logger = logging.getLogger("yuyutsava.context.compaction")

# Threads whose next model call should compact regardless of the token
# threshold. Set by the ``ctx_compact`` tool (context.tools) and consumed —
# check-and-clear — by ``abefore_model`` below. Process-local by design: the
# tool call and the following model call run in the same event loop, and a
# stale flag after a crash merely no-ops on the next compactable turn.
_FORCE_COMPACT: set[str] = set()


def request_compaction(thread_id: str) -> None:
    """Mark *thread_id* for forced compaction on its next model call."""
    if thread_id:
        _FORCE_COMPACT.add(thread_id)


YUYUTSAVA_SUMMARY_PROMPT = """<role>
Context Extraction Assistant
</role>

<primary_objective>
The conversation history below is about to be REPLACED by the context you
extract here. Future turns will see only your extraction plus the most
recent messages — so anything you omit is gone. Extract the highest-value
context for continuing the task.
</primary_objective>

<instructions>
Structure your extraction using EXACTLY the following sections. Every
section is mandatory — write "None" if a section has nothing to report.

## SESSION INTENT
The user's original goal/request, restated faithfully. What is the overall
task this session is trying to accomplish?

## DECISIONS MADE
Key choices, conclusions, and strategies settled so far — with the
reasoning. Include rejected options and why they were rejected, so they are
not re-litigated.

## WORK COMPLETED
What has already been done. Be specific enough that no completed action is
ever repeated.

## ARTIFACTS
Files created/modified/read (full paths), and every offloaded artifact id
(art_…) still relevant — these ids are retrievable later via
ctx_fetch_artifact / ctx_grep_artifact, so losing an id loses the data.

## CURRENT STATE / NEXT STEP
Where the work stands right now and the single next concrete action.

## OPEN QUESTIONS
Unresolved questions, blockers, or things awaiting the user.
</instructions>

{readback_note}
Respond ONLY with the extracted context in the format above. No preamble,
no closing remarks.

<messages>
Messages to summarize:
{messages}
</messages>"""

# Spliced into the prompt above (by replace, not format — ``{messages}`` is
# langchain's placeholder and must survive untouched) only when the agent
# actually has the ctx_history* tools.
READBACK_NOTE = """
Note: these messages are not being deleted — they stay readable verbatim via
ctx_history / ctx_history_grep / ctx_history_message(seq). So prefer naming
where a detail lives (an artifact id, a file path, a tool call) over copying
it out in full, and never invent a value you are unsure of: it can be looked
up.
"""

# Appended to the summary that stands in for the evicted turns, so the surviving
# state itself says where the rest went. Without this the model has a summary
# and no reason to believe anything more is available.
_READBACK_FOOTER = (
    "\n\nThe summarized turns are still recorded verbatim. Recover any detail "
    "with ctx_history_grep(pattern) to find it, ctx_history(after_seq=N) to "
    "list turns, or ctx_history_message(seq) to read one in full."
)

# Tool-call arguments worth stubbing once the turn they belong to is old: the
# content was already written somewhere durable, so carrying a second copy in
# every later request buys nothing. Value = the argument holding the bulk, and
# the argument naming where it landed (``None`` = recoverable only through the
# verbatim history).
_STUBBABLE_ARGS: dict[str, tuple[str, str | None]] = {
    "tr_write_file": ("content", "path"),
    "sk_write_skill": ("body", "name"),
    "artifact_create": ("content", None),
}

# Below this an argument is not worth stubbing — the stub itself costs tokens.
_STUB_MIN_CHARS = 1_000

# Recent messages never stubbed: the agent may still be working on what it
# just wrote. Applied only at compaction time, so the boundary is fixed once
# rather than sliding every turn (a sliding boundary would rewrite the cached
# prompt prefix on every call and cost far more than the stub saves).
_STUB_KEEP_RECENT = 6


def thinking_reported(messages: list[AnyMessage]) -> int:
    """The thinking tokens the latest reply reported, inside its total."""
    reply = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
    return thinking_count(reply)[0] if reply is not None else 0


@dataclass(frozen=True)
class SummarySinks:
    """Who is given a summary once it has replaced the older messages."""

    #: Keeps it, so a resumed thread starts from it.
    store: ThreadSummaryStore | None = None
    #: A memory store (async ``add``), so other threads can recall it.
    memory: Any | None = None
    #: Told the thread and the ids of the messages it still shows.
    on_evicted: Callable[[str, Collection[str]], None] | None = None


class YuyutsavaCompactionMiddleware(SummarizationMiddleware):
    """SummarizationMiddleware + pinning, persistence, and resume injection."""

    def __init__(
        self,
        *,
        model: BaseChatModel,
        settings: ContextSettings,
        sinks: SummarySinks = SummarySinks(),
        role: str = "agent",
        history_readback: bool = False,
        active: Callable[[str], Any | None] | None = None,
    ) -> None:
        super().__init__(
            model,
            trigger=("tokens", settings.compact_trigger_tokens),
            keep=("messages", settings.keep_messages),
            summary_prompt=YUYUTSAVA_SUMMARY_PROMPT.replace(
                "{readback_note}", READBACK_NOTE if history_readback else ""
            ),
            trim_tokens_to_summarize=settings.summarizer_input_tokens,
        )
        count = self.token_counter
        self.token_counter = lambda messages: (
            count(without_thinking(messages)) + file_tokens(messages)
        )
        self._settings = settings
        self._summary_store = sinks.store
        self._memory = sinks.memory
        self._on_evicted = sinks.on_evicted
        self._role = role
        # True when a transcript store is wired, i.e. the ctx_history* tools
        # exist for this agent. Everything that promises the model a read-back
        # path is conditional on it — a promise we cannot keep is worse than
        # no promise, because the model stops preserving detail in summaries.
        self._history_readback = history_readback
        # The model a thread's turn runs on when a conversation switched away
        # from the one this agent was built with (llm/switch); its
        # window, not the build-time one, is what the trigger steers under.
        self._active = active

    # ------------------------------------------------------------------
    # Compaction (async path — the whole runtime streams via astream)
    # ------------------------------------------------------------------

    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        messages: list[AnyMessage] = state["messages"]
        self._ensure_message_ids(messages)

        # Agent-requested compaction (ctx_compact): consume the flag whether
        # or not anything ends up summarizable — a stuck flag must never make
        # every later turn re-attempt a forced pass.
        thread_id = thread_id_from_runtime(default="")
        forced = thread_id in _FORCE_COMPACT
        if forced:
            _FORCE_COMPACT.discard(thread_id)

        total_tokens = self.token_counter(messages)
        if not forced and not self._past_trigger(messages, total_tokens, thread_id):
            return None

        pinned = self._pinned_head(messages)
        rest = messages[len(pinned) :]

        keep_n = int(self.keep[1])
        cutoff = self._find_safe_cutoff(rest, keep_n)
        if cutoff <= 0:
            return None
        to_summarize, preserved = rest[:cutoff], rest[cutoff:]
        if not to_summarize:
            return None

        # Pinned messages are included in the summarizer's *input* (so the
        # summary is anchored to the real task) but stay verbatim in state.
        summary = await self._summary_of([*pinned, *to_summarize], thread_id)
        if summary is None:
            return None
        new_messages = self._build_new_messages(self._with_readback(summary))
        # Compaction is the one moment the prompt prefix is rewritten anyway,
        # so it is also the only cheap moment to drop bulky already-persisted
        # tool arguments from the surviving tail.
        preserved = self._stub_bulky_args(preserved)

        logger.info(
            "%s: compacted %d msgs (~%d tokens) → summary + %d pinned + %d kept",
            self._role,
            len(to_summarize),
            total_tokens,
            len(pinned),
            len(preserved),
        )
        # Compaction is the only step that removes messages from state, so
        # "how many times has this conversation been compacted" is the number
        # that says whether its window is under pressure. Counted here, on the
        # path that actually rewrites state — not where the trigger is tested.
        note_compaction(thread_id)
        await self._persist_summary(summary)
        if self._on_evicted is not None:
            self._on_evicted(thread_id, [str(m.id) for m in (*pinned, *preserved)])

        return {
            "messages": [
                RemoveMessage(id=REMOVE_ALL_MESSAGES),
                *pinned,
                *new_messages,
                *preserved,
            ]
        }

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        # Sync invocation path: same pinning/cutoff logic, but summary
        # persistence is skipped (the stores are async-only). The runtime
        # streams everything via astream, so this path is test/edge-only.
        messages: list[AnyMessage] = state["messages"]
        self._ensure_message_ids(messages)
        total_tokens = self.token_counter(messages)
        if not self._past_trigger(messages, total_tokens, thread_id_from_runtime(default="")):
            return None
        pinned = self._pinned_head(messages)
        rest = messages[len(pinned) :]
        cutoff = self._find_safe_cutoff(rest, int(self.keep[1]))
        if cutoff <= 0:
            return None
        to_summarize, preserved = rest[:cutoff], rest[cutoff:]
        if not to_summarize:
            return None
        summary = self._create_summary([*pinned, *to_summarize])
        if summary.startswith("Error generating summary"):
            return None
        logger.debug("%s: sync compaction path — summary not persisted", self._role)
        return {
            "messages": [
                RemoveMessage(id=REMOVE_ALL_MESSAGES),
                *pinned,
                *self._build_new_messages(self._with_readback(summary)),
                *self._stub_bulky_args(preserved),
            ]
        }

    # ------------------------------------------------------------------
    # Overflow fallback
    # ------------------------------------------------------------------

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        """Retry once, summarized, when the provider refuses the prompt as too long.

        The trigger steers under the window, but a token estimate can be wrong,
        and a turn's tool results can outgrow the window between two checks. The
        retry sends the summary and the recent tail in place of the older
        messages; the thread's own state compacts before its next call
        (:func:`request_compaction`), so the next call fits too. Only this call
        is summarized here, so the summary is not persisted — the compaction that
        follows writes the one that is.
        """
        try:
            return await handler(request)
        except Exception as exc:
            if not is_context_overflow(exc):
                raise
            overflow = exc
        thread_id = thread_id_from_runtime(default="")
        retry = await self._summarized(list(request.messages), thread_id)
        if retry is None:
            raise overflow
        logger.warning(
            "%s: the provider refused the prompt as too long for the window (%s); "
            "retrying once with older messages summarized",
            self._role,
            overflow,
        )
        request_compaction(thread_id)
        return await handler(request.override(messages=retry))

    async def _summarized(
        self, messages: list[AnyMessage], thread_id: str
    ) -> list[AnyMessage] | None:
        """*messages* with everything but the pinned head and recent tail summarized.

        ``None`` when nothing can be cut without splitting a tool call from its
        result, or no model would summarize it — the overflow then stands.
        """
        pinned = self._pinned_head(messages)
        rest = messages[len(pinned) :]
        cutoff = self._find_safe_cutoff(rest, int(self.keep[1]))
        if cutoff <= 0:
            return None
        summary = await self._summary_of([*pinned, *rest[:cutoff]], thread_id)
        if summary is None:
            return None
        return [
            *pinned,
            *self._build_new_messages(self._with_readback(summary)),
            *self._stub_bulky_args(rest[cutoff:]),
        ]

    async def _summary_of(self, messages: list[AnyMessage], thread_id: str) -> str | None:
        """*messages* summarized, by the Summaries model or else the turn's own.

        ``None`` when neither would: losing a summary costs room in the window,
        and evicting without one costs the conversation.
        """
        trimmed = self._trim_messages_for_summary(messages)
        if not trimmed:
            return None
        prompt = self.summary_prompt.format(messages=get_buffer_string(trimmed)).rstrip()
        active = self._active(thread_id) if self._active is not None else None
        for model in (self.model, getattr(active, "model", None)):
            if model is None:
                continue
            try:
                # The turn is waiting, and there is another model to ask.
                with patience(QUICK):
                    reply = await model.ainvoke(
                        prompt, config={"metadata": {"lc_source": "summarization"}}
                    )
            except Exception as exc:  # noqa: BLE001 — the next model, then no compaction
                logger.warning("%s: no summary: %s", self._role, readable_failure(exc))
                continue
            if summary := reply.text.strip():
                return summary
        return None

    # ------------------------------------------------------------------
    # Resume injection
    # ------------------------------------------------------------------

    async def abefore_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """Re-inject the latest persisted summary on an empty-history resume.

        Fires when a thread restarts with at most the fresh task message in
        state (checkpoints swept / crash) but a summary survives in the
        store. Fresh threads have no stored summary, so this is a no-op for
        them.
        """
        if self._summary_store is None:
            return None
        messages = state.get("messages", []) if isinstance(state, dict) else []
        if len(messages) > 1:
            return None
        thread_id = thread_id_from_runtime(default="")
        if not thread_id:
            return None
        try:
            row = await self._summary_store.latest(thread_id)
        except Exception:
            logger.exception("compaction: summary lookup failed on resume")
            return None
        if row is None:
            return None
        logger.info(
            "%s: resumed thread %s with persisted summary v%d",
            self._role,
            thread_id,
            row.version,
        )
        return {
            "messages": [
                SystemMessage(
                    content=self._with_readback(
                        "Recovered context from a previous session of this "
                        f"thread (summary v{row.version}):\n\n{row.summary}"
                    ),
                )
            ]
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _past_trigger(self, messages: list[AnyMessage], total_tokens: int, thread_id: str) -> bool:
        """Whether *messages* fill enough of the window the turn's model has to compact.

        The base class's ``("tokens", N)`` test, with *N* from the model in use:
        a conversation switched to a smaller window must compact before it
        overflows, and one switched to a larger window must not lose history the
        model could still hold.
        """
        active = self._active(thread_id) if self._active is not None else None
        threshold = self._settings.trigger_for(getattr(active, "context_window", None))
        # A reported total includes the reply's thinking, which never joins the context,
        # and files that only went with the turn before.
        gone = thinking_reported(messages) + file_tokens_released(messages)
        return total_tokens >= threshold or self._should_summarize_based_on_reported_tokens(
            messages, threshold + gone
        )

    def _with_readback(self, summary: str) -> str:
        """Summary text plus the read-back footer, when there is one to offer."""
        return f"{summary}{_READBACK_FOOTER}" if self._history_readback else summary

    def _stub_bulky_args(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        """Replace already-persisted bulk tool arguments with a pointer.

        A ``tr_write_file(content=…)`` or ``artifact_create(content=…)`` call
        carries the whole payload, and that payload is then re-sent with every
        later request for the rest of the session — this session re-sent 7,564
        chars of artifact HTML on all 97 calls. The file and the artifact are
        on disk, so the copy in the prompt is pure duplication.

        This is **not** truncation: the transcript store dedups on message id,
        so the row it already holds keeps the original arguments in full, and
        the stub names how to read them back. Nothing becomes unreachable.

        The provider payload is built straight from ``tool_calls`` (Vertex:
        ``FunctionCall({"name": tc["name"], "args": tc["args"]})``), so only
        ``args`` values change — ``id`` and ``name`` are preserved, which is
        also what keeps Gemini thought-signature lookups matching.
        """
        if len(messages) <= _STUB_KEEP_RECENT:
            return messages
        cutoff = len(messages) - _STUB_KEEP_RECENT
        out: list[AnyMessage] = []
        stubbed = 0
        saved = 0
        for i, msg in enumerate(messages):
            calls = getattr(msg, "tool_calls", None)
            if i >= cutoff or not calls:
                out.append(msg)
                continue
            new_calls = []
            changed = False
            for call in calls:
                rewritten, freed = self._stub_one_call(call)
                if freed:
                    changed = True
                    stubbed += 1
                    saved += freed
                new_calls.append(rewritten)
            if not changed:
                out.append(msg)
                continue
            try:
                out.append(msg.model_copy(update={"tool_calls": new_calls}))
            except Exception:  # noqa: BLE001 — never drop a message over this
                logger.debug("compaction: could not stub args on %r", msg, exc_info=True)
                out.append(msg)
        if stubbed:
            logger.info(
                "%s: stubbed %d bulky tool arg(s) in the kept tail (~%d chars freed "
                "per later call)",
                self._role,
                stubbed,
                saved,
            )
        return out

    def _stub_one_call(self, call: Any) -> tuple[Any, int]:
        """``(call, chars_freed)`` — ``chars_freed == 0`` means untouched."""
        if not isinstance(call, dict):
            return call, 0
        spec = _STUBBABLE_ARGS.get(str(call.get("name") or ""))
        if spec is None:
            return call, 0
        arg_name, locator_arg = spec
        args = call.get("args")
        if not isinstance(args, dict):
            return call, 0
        value = args.get(arg_name)
        if not isinstance(value, str) or len(value) < _STUB_MIN_CHARS:
            return call, 0

        locator = str(args.get(locator_arg) or "") if locator_arg else ""
        if locator_arg and not locator:
            # No path/name to point at: leave the argument alone rather than
            # replace it with a stub nobody can resolve.
            return call, 0
        if locator_arg == "path":
            how = f'read it back with tr_read_file("{locator}")'
        elif locator_arg == "name":
            how = f'read it back with sk_read_skill("{locator}")'
        elif self._history_readback:
            how = "find it with ctx_history_grep, then ctx_history_message(seq)"
        else:
            # Nothing to point at and no history readers wired.
            return call, 0

        new_args = dict(args)
        new_args[arg_name] = f"<stubbed: {len(value):,} chars, already written — {how}>"
        freed = len(value) - len(new_args[arg_name])
        return {**call, "args": new_args}, max(0, freed)

    def _pinned_head(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        """Leading Human/System messages (the task) — never summarized away.

        Stops at the first AI/Tool message so pinning can never split an
        AIMessage from its ToolMessages.
        """
        pinned: list[AnyMessage] = []
        for m in messages[: self._settings.pin_first_messages]:
            if isinstance(m, (HumanMessage, SystemMessage)):
                pinned.append(m)
            else:
                break
        return pinned

    async def _persist_summary(self, summary: str) -> None:
        """Write the summary to the store + memory. Never raises."""
        thread_id = thread_id_from_runtime(default="")
        if not thread_id:
            return
        token_count = 0
        try:
            token_count = int(self.token_counter([HumanMessage(content=summary)]))
        except Exception:  # noqa: BLE001 — the counter is pluggable; the summary still stores
            logger.warning(
                "counting the summary's tokens failed; storing it with token_count=0",
                exc_info=True,
            )
        if self._summary_store is not None:
            try:
                version = await self._summary_store.put(thread_id, summary, token_count=token_count)
                logger.debug("compaction: stored summary v%d for %s", version, thread_id)
            except Exception:
                logger.exception("compaction: failed to persist summary")
        if self._memory is not None:
            try:
                await self._memory.add(kind="summary", text=summary, source_thread_id=thread_id)
            except Exception:
                logger.exception("compaction: failed to embed summary into memory")
