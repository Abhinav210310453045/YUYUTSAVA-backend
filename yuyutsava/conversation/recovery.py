"""What a turn does about a history the model will not continue from.

Two moments, one sequence (read the checkpoint, :func:`~.repair.diagnose`,
repair). **Before every turn** (:func:`repair_before_turn`), so no message is
sent into a history in a shape the model refuses; and **after a turn came back
empty** (:func:`recover_empty_turn`), where the turn is retried — first on the
same history, then with a hidden nudge — and the user is always told what
happened. **On request** (:func:`retry_last_turn`), the same re-run starts a
turn the user asked to retry without sending anything new.

A notice the user can act on names the actions (:data:`RETRY`,
:data:`NEW_CHAT`) instead of spelling a command: the terminal shows them as
``/retry`` and ``/new``, the app as buttons. One text serves every surface.

:mod:`~yuyutsava.conversation.repair` rewrites the checkpoint; this module
decides when to, and what the user hears about it. Nothing here raises into
a turn — the user is waiting on both paths.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, RemoveMessage

from yuyutsava.conversation.repair import (
    OUT_OF_ROOM,
    Cause,
    diagnose,
    repair_orphan_tool_calls,
    stop_reason_of,
)
from yuyutsava.core.streaming import StreamEvent
from yuyutsava.llm.failures import ModelGaveUp
from yuyutsava.text import internal_kwargs, is_internal

logger = logging.getLogger("yuyutsava.conversation.recovery")

# An async sink for stream events; sync callables are also accepted and called
# directly (the result is awaited only when it's awaitable).
EventSink = Callable[[StreamEvent], Awaitable[None] | None]
#: One pass of the graph: ``(input, resume_value) -> (final_text, steps)``. The
#: input is the user's text, a prepared message, or ``None`` to continue from the
#: checkpoint as it stands.
Drive = Callable[[str | BaseMessage | None, object | None], Awaitable[tuple[str, int]]]

#: The graph node the retry writes its repair as, so the model runs next. Pinned
#: by ``test/framework_contract/test_retry_node_contract.py``.
TOOLS_NODE = "tools"

#: What the second retry says. It changes the input, which is what breaks a
#: near-deterministic model out of repeating the same empty think; it is marked
#: internal, so no history view shows it.
NUDGE = (
    "(Automatic retry: your previous reply was empty.) Reply to my last message now, "
    "using the tool results above if there are any. If nothing is left to do, say so briefly."
)

#: What the only retry says when a reply went past the model's limit. Running the
#: same call again writes the same reply and bills it again, so the input changes.
CUT_OFF_NUDGE = (
    "(Automatic retry: your previous reply went past the most you can write at once, so "
    "nothing from it was kept.) Do the work in smaller pieces: split a large file or "
    "artifact across several shorter steps, and think briefly."
)

#: Thinking tokens that can explain a reply cut off at the model's limit. Tokens of
#: a discarded tool call are not reported, so a cut-off call shows a small count,
#: 164 to 376 in the seven failures of 2026-10-31, and that is no sign of thinking.
_LONG_THINK = 4096


@dataclass(frozen=True)
class NoticeAction:
    """Something the user can do about a notice. Each surface decides how to offer it."""

    id: str
    label: str

    def wire(self) -> dict[str, str]:
        return {"id": self.id, "label": self.label}


#: Run the model again on the conversation as it stands (:func:`retry_last_turn`).
RETRY = NoticeAction("retry", "Retry")
#: Leave this conversation and start an empty one.
NEW_CHAT = NoticeAction("new_chat", "New chat")
#: Every action a notice can carry. A surface that offers actions handles each.
NOTICE_ACTIONS = (RETRY, NEW_CHAT)

#: The ``code`` of the notice that ends an unanswerable turn.
EMPTY_TURN = "empty_turn"
#: The ``code`` of the notice for a turn the user stopped because its model didn't answer.
MODEL_STOPPED = "model_stopped"


def repair_summary(found: Any, *, close_turn: bool = True) -> str:
    """Plain-English list of what a repair changed, for a user-facing notice.

    "1 tool call was cancelled" was the only story the notice could tell, so a
    repair that closed an unfinished turn or dropped an empty reply announced
    itself as something it was not.
    """
    parts: list[str] = []
    n = len(getattr(found, "cancelled", ()))
    if n:
        parts.append(f"{n} cancelled tool call{'s' if n != 1 else ''}")
    parked = () if close_turn else getattr(found, "parked", ())
    n = len(set(getattr(found, "dangling", ())) - set(parked))
    if n:
        parts.append(f"{n} tool call{'s' if n != 1 else ''} with no result")
    n = len(getattr(found, "empty_assistant", ()))
    if n:
        parts.append(f"{n} empty repl{'ies' if n != 1 else 'y'}")
    if close_turn and getattr(found, "unclosed_turn", False):
        parts.append("an unfinished turn")
    if not parts:
        return "nothing to repair"
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


@dataclass(frozen=True)
class EmptyReply:
    """What the model reported about a reply that carried no text and no call."""

    finish_reason: str
    input_tokens: int
    output_tokens: int
    thinking_tokens: int

    @property
    def ran_out_of_room(self) -> bool:
        """The reply went past the model's limit, and nothing of it came back."""
        return self.finish_reason in OUT_OF_ROOM

    @property
    def spent_thinking(self) -> bool:
        """Thinking is what used the limit up, rather than the reply itself."""
        return self.ran_out_of_room and self.thinking_tokens >= _LONG_THINK

    def describe(self) -> str:
        reason = self.finish_reason or "unknown"
        return (
            f"finish_reason={reason}, {self.input_tokens:,} in, "
            f"{self.output_tokens:,} out, {self.thinking_tokens:,} thinking"
        )


def _token(usage: Any, *path: str) -> int:
    for key in path:
        usage = usage.get(key) if isinstance(usage, dict) else getattr(usage, key, None)
        if usage is None:
            return 0
    try:
        return int(usage)
    except (TypeError, ValueError):
        return 0


def describe_empty_reply(messages: Any) -> EmptyReply | None:
    """What the latest empty reply in *messages* reported, or ``None`` if there is none.

    Read before the repair removes the message: it is the only record of why
    the model said nothing (the reason is logged nowhere else, and the usage row
    leaves out the tokens of a tool call the limit cut off).
    """
    empty = set(diagnose(messages).empty_assistant)
    reply = next(
        (m for m in reversed(list(messages or ())) if getattr(m, "id", None) in empty),
        None,
    )
    if reply is None:
        return None
    usage = getattr(reply, "usage_metadata", None) or {}
    return EmptyReply(
        finish_reason=stop_reason_of(reply),
        input_tokens=_token(usage, "input_tokens"),
        output_tokens=_token(usage, "output_tokens"),
        thinking_tokens=_token(usage, "output_token_details", "reasoning"),
    )


async def _checkpoint_messages(agent: Any, thread_id: str) -> list[Any]:
    """The thread's checkpointed messages; empty when they cannot be read."""
    try:
        state = await agent.aget_state({"configurable": {"thread_id": thread_id}})
    except Exception:  # noqa: BLE001 — diagnostics must not block the recovery
        logger.debug("checkpoint read for diagnostics failed", exc_info=True)
        return []
    return list(state.values.get("messages", [])) if state and state.values else []


async def inspect_and_repair(
    agent: Any,
    thread_id: str,
    *,
    close_turn: bool = True,
    cause: Cause = Cause.INTERRUPTED_BY_USER,
    as_node: str | None = None,
    what: str,
) -> tuple[Any | None, int]:
    """Read *thread_id*'s checkpoint, diagnose it, and repair if needed.

    Returns ``(findings, repaired)``. ``findings`` is ``None`` only when
    the inspection itself failed, which is why the two are returned
    together: a caller cannot tell "nothing was wrong" from "we could not
    look" any other way, and they lead to different notices.

    Never raises. Both callers reach this on a path where the user is
    waiting — before a turn, or after one came back empty — and a failed
    inspection must not block the turn or swallow the reply.
    """
    try:
        state = await agent.aget_state({"configurable": {"thread_id": thread_id}})
        messages = state.values.get("messages", []) if state and state.values else []
        found = diagnose(messages)
        if not found.any(close_turn=close_turn) and as_node is None:
            return found, 0
        repaired = await repair_orphan_tool_calls(
            agent,
            thread_id,
            cause=cause,
            close_turn=close_turn,
            as_node=as_node,
        )
        return found, repaired
    except Exception:  # noqa: BLE001 — see the docstring
        logger.debug("%s failed", what, exc_info=True)
        return None, 0


async def repair_before_turn(
    agent: Any,
    thread_id: str,
    on_event: EventSink,
    *,
    close_turn: bool = True,
) -> None:
    """Repair an interrupted tool call before sending anything new.

    Costs one checkpoint read per turn, which is nothing beside a model
    call, and buys an unconditional guarantee: a conversation cannot be
    sent into the model in a shape it refuses to continue from. The
    alternative — repairing only where a front happens to know it just
    cancelled something — is how the app path ended up with no repair at
    all while the CLI resume path had one.
    """
    found, repaired = await inspect_and_repair(
        agent, thread_id, close_turn=close_turn, what="pre-turn repair"
    )
    if repaired:
        await notice(
            on_event,
            "info",
            "Picking up after an interruption — "
            + repair_summary(found, close_turn=close_turn)
            + ".",
        )


async def recover_empty_turn(
    agent: Any,
    thread_id: str,
    on_event: EventSink,
    drive: Drive,
) -> tuple[str, int]:
    """A turn produced nothing. Try to fix it, and never stay silent.

    Two failures end here: a reply past the model's limit, which comes back with
    no text and no call because a cut-off call is discarded whole; and a model that
    says nothing, which at a low temperature does the same again on the same history.

    A reply past the limit goes straight to a nudge to work in smaller pieces:
    a re-run would write the same reply and bill it again. Anything else climbs a
    ladder, each rung only when the one before came back empty:

    1. **Re-run the model** on the same history: the empty reply is removed and
       the repair is written as the tools node, so the graph's next step is the
       model. No message is added — the user's is already in the history, and
       sending it twice would make the model answer itself. Handles the
       transient case.
    2. **Nudge**: one hidden instruction to reply now. A changed input is what
       breaks a near-deterministic model out of repeating itself.
    3. **Give up visibly**: close the turn with an honest note to the model and
       tell the user, who can start a new chat or try again.

    The user hears about it at every stage — silence is indistinguishable from
    a hang, and it is the one outcome a conversational agent must never produce.
    """
    steps = 0
    facts = describe_empty_reply(await _checkpoint_messages(agent, thread_id))
    if facts is not None:
        logger.warning("empty reply on thread=%s: %s", thread_id, facts.describe())
    found, _ = await inspect_and_repair(
        agent,
        thread_id,
        close_turn=False,
        cause=Cause.EMPTY_REPLY,
        as_node=TOOLS_NODE,
        what="empty-turn repair",
    )
    await notice(on_event, "warning", _retrying_text(facts, found))

    cut_off = facts is not None and facts.ran_out_of_room
    nudge = _nudge(CUT_OFF_NUDGE if cut_off else NUDGE)
    rungs = (("nudge", nudge),) if cut_off else (("re-run", None), ("nudge", nudge))
    for rung, retry_input in rungs:
        try:
            final, taken = await drive(retry_input, None)
            steps += taken
        except ModelGaveUp:
            raise  # the user said stop
        except Exception:  # noqa: BLE001 — a failed rung falls through to the next, then to the notice
            logger.exception("empty-turn retry (%s) failed on thread=%s", rung, thread_id)
            final = ""
        if final:
            return final, steps
        if rung == "re-run":
            # The re-run came back empty too: clear that reply before the nudge.
            await inspect_and_repair(
                agent,
                thread_id,
                close_turn=False,
                cause=Cause.EMPTY_REPLY,
                what="empty-turn repair",
            )

    # Giving up: take the nudge back out — an unanswered "reply now" would sit in
    # front of the user's next message — then close the turn honestly.
    await _remove(agent, thread_id, nudge.id)
    await inspect_and_repair(
        agent, thread_id, cause=Cause.EMPTY_REPLY, what="closing an empty turn"
    )
    await notice(
        on_event, "error", _gave_up_text(facts), code=EMPTY_TURN, actions=(RETRY, NEW_CHAT)
    )
    logger.warning("empty turn on thread=%s (retries empty) — surfaced to the user", thread_id)
    return "", steps


async def _remove(agent: Any, thread_id: str, message_id: str | None) -> None:
    """Remove one message from the checkpoint; a failure only costs a stray note."""
    try:
        await agent.aupdate_state(
            {"configurable": {"thread_id": thread_id}},
            {"messages": [RemoveMessage(id=message_id)]},
        )
    except Exception:  # noqa: BLE001 — the give-up notice must still go out
        logger.debug("removing the retry nudge failed", exc_info=True)


def _nudge(text: str) -> HumanMessage:
    return HumanMessage(
        content=text, id=str(uuid.uuid4()), additional_kwargs=internal_kwargs("retry_nudge")
    )


def _retrying_text(facts: EmptyReply | None, found: Any) -> str:
    why = "The model returned an empty reply"
    if facts is not None and facts.spent_thinking:
        why = "The model reached the most it can write in one go while thinking, so no reply came"
    elif facts is not None and facts.ran_out_of_room:
        why = "The model's reply went past the most it can write in one go, so none of it came"
    extra = [
        part
        for part, n in (
            ("cancelled tool call", len(getattr(found, "cancelled", ()))),
            ("tool call with no result", len(getattr(found, "dangling", ()))),
        )
        if n
    ]
    repaired = f" (also repaired: {', '.join(extra)})" if extra else ""
    if facts is not None and facts.ran_out_of_room:
        return f"{why}{repaired}. Asking it to work in smaller pieces."
    return f"{why}{repaired}. Retrying."


def _gave_up_text(facts: EmptyReply | None) -> str:
    # No "try /new": the actions say what can be done, and each surface offers them
    # its own way.
    kept = "Your message is still in this conversation."
    if facts is not None and facts.ran_out_of_room:
        return (
            "The model could not answer: its reply was too long for it to write in one go, "
            f"even in smaller pieces. {kept}"
        )
    return (
        "The model could not answer: it kept replying with nothing — no text and no tool "
        f"call, on a re-run and after a nudge. {kept}"
    )


async def retry_last_turn(
    agent: Any,
    thread_id: str,
    on_event: EventSink,
    drive: Drive,
) -> tuple[str, int]:
    """Run the model again on the conversation as it stands — the user's Retry.

    Sends nothing new: the user's message is already in the history. What is
    retried is whatever the last turn left unanswered — a turn closed by
    :func:`recover_empty_turn` or by an interruption (the closing note is
    removed; the model would otherwise read its own "I did not reply"), or a
    turn that died before the model answered (history ends on the user's
    message or a tool result). A turn that was answered has nothing to retry,
    and the user is told so rather than charged for a second answer.

    Comes back empty again and it is the same ladder as any empty turn; raises
    and the error is the turn's, as for any other turn.
    """
    messages = await _checkpoint_messages(agent, thread_id)
    last = messages[-1] if messages else None
    if isinstance(last, AIMessage) and is_internal(last.additional_kwargs):
        await _remove(agent, thread_id, last.id)
    elif last is None or (isinstance(last, AIMessage) and not last.tool_calls):
        await notice(on_event, "info", "Nothing to retry: the last message has been answered.")
        return "", 0
    # Written as the tools node so the model runs next; a call left with no
    # result gets one ("INCOMPLETE… call it again if still wanted").
    await inspect_and_repair(
        agent,
        thread_id,
        close_turn=False,
        cause=Cause.EMPTY_REPLY,
        as_node=TOOLS_NODE,
        what="retry repair",
    )
    # Not caught: a retry that fails — the provider still busy, say — fails the
    # way any turn does, with its own error. Reporting it as an empty reply
    # would tell the user the wrong story.
    final, steps = await drive(None, None)
    if final:
        return final, steps
    final, extra = await recover_empty_turn(agent, thread_id, on_event, drive)
    return final, steps + extra


async def stopped_waiting(on_event: EventSink, gave_up: ModelGaveUp) -> str:
    """The user stopped a turn whose model didn't answer: say where that leaves them."""
    text = f"Stopped. {gave_up.words.title}. Your message is still in this conversation."
    await notice(on_event, "info", text, code=MODEL_STOPPED, actions=(RETRY, NEW_CHAT))
    return ""


async def notice(
    on_event: EventSink,
    level: str,
    text: str,
    *,
    code: str | None = None,
    actions: tuple[NoticeAction, ...] = (),
) -> None:
    """Tell the user something the stream itself did not say.

    ``code`` names the situation for a surface that treats it specially;
    ``actions`` are what the user can do about it. Both are left out when
    unset, so a plain notice has the shape it always had.
    """
    data: dict[str, Any] = {"level": level, "text": text}
    if code is not None:
        data["code"] = code
    if actions:
        data["actions"] = [a.wire() for a in actions]
    await emit(on_event, StreamEvent("notice", data))


async def emit(on_event: EventSink, ev: StreamEvent) -> None:
    """Forward one synthesised event, tolerating a sink that raises."""
    try:
        result = on_event(ev)
        if result is not None:
            await result
    except Exception:  # noqa: BLE001 — a broken event sink must not stop the notice path
        logger.debug("event sink raised on a synthesised notice", exc_info=True)
