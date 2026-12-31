"""``ConversationService`` — the I/O-agnostic multi-turn agent loop.

This is the single conversational engine shared by every human↔agent interface:
the terminal CLI REPL (``cli/commands/chat_repl.py``), the Electron text chat,
and the voice agent. It owns *what a conversation is* — a session row, a
``thread_id``, and a turn loop over :func:`astream_agent_iter` — while leaving
*how the human talks to it* (stdin/print, WebSocket text, or STT/TTS audio) to
the caller via two hooks:

  * ``on_event``  — an async sink called once per :class:`StreamEvent`
    (``token`` / ``tool_call`` / ``tool_result`` / ``log`` / ``final``). The
    terminal passes its ``ChatRenderer.render``; the daemon passes a function
    that serializes the event onto a WebSocket; the voice path additionally
    accumulates ``token`` text into the TTS announcer.
  * ``ask_handler`` — an async HITL bridge invoked on graph interrupts
    (permission / question). Same contract as today's CLI ``_ask_handler``.

The service deliberately does **not** build the agent. The caller constructs an
:class:`~yuyutsava.core.engine.AgentBundle` (via
:func:`yuyutsava.core.agent_stack.build_agent_stack`) with its own settings and
execution mode, then hands it in. That keeps this module free of CLI/daemon
config concerns and lets the daemon reuse its already-running async-subagent
host — so a voice or text conversation delegates background work to the
orchestrator exactly the way the CLI does.
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Awaitable, Callable

from langchain_core.messages import BaseMessage, HumanMessage

from yuyutsava.conversation.recovery import (
    EventSink,
    emit,
    recover_empty_turn,
    repair_before_turn,
    retry_last_turn,
    stopped_waiting,
)
from yuyutsava.conversation.sessions import CoalescedTicker, count_memory_files, resolve_session
from yuyutsava.conversation.titles import derive_session_title
from yuyutsava.core.engine import AgentBundle
from yuyutsava.core.streaming import StreamEvent, astream_agent_iter
from yuyutsava.llm.desk import model_desk
from yuyutsava.llm.failures import ModelGaveUp
from yuyutsava.llm.quirks.attached_files import FilePointer, message_with_files
from yuyutsava.storage.models import Session
from yuyutsava.storage.sessions import SessionStore

logger = logging.getLogger("yuyutsava.conversation.service")

AskHandler = Callable[[object], Awaitable[str]]


def _as_message(said: str | BaseMessage) -> BaseMessage:
    return HumanMessage(said, id=str(uuid.uuid4())) if isinstance(said, str) else said


class ConversationService:
    """One live multi-turn conversation bound to a session + agent bundle."""

    def __init__(
        self,
        *,
        store: SessionStore,
        session: Session,
        workspace: Path,
        bundle: AgentBundle | None = None,
        bundle_factory: "Callable[[], Awaitable[AgentBundle]] | None" = None,
        agent_path: str = "cli",
        recursion_limit: int = 1000,
        bookkeep: bool = True,
    ) -> None:
        if bundle is None and bundle_factory is None:
            raise ValueError("ConversationService needs a bundle or a bundle_factory")
        self.bundle = bundle
        self._bundle_factory = bundle_factory
        self.store = store
        self.session = session
        self.workspace = workspace
        self.agent_path = agent_path
        self.recursion_limit = recursion_limit
        self._ticker = CoalescedTicker(store, session.id) if bookkeep else None
        # How many user turns actually ran on this service. Used to discard a
        # freshly-created session that was opened but never used (e.g. the user
        # opened the Chat/Voice tab or the overlay and said nothing) so the
        # Sessions history doesn't fill with empty, seconds-old rows.
        self._turns_ran = 0

    @property
    def turns_ran(self) -> int:
        return self._turns_ran

    async def _ensure_bundle(self) -> AgentBundle:
        """Return the agent bundle, building it lazily on first turn.

        The daemon passes a ``bundle_factory`` so the (heavy) stack build happens
        inside the first ``run_turn`` — which runs in a cancellable task — rather
        than blocking the WS handshake/receive loop. The CLI passes a ready
        ``bundle`` so this is a no-op.
        """
        if self.bundle is None:
            assert self._bundle_factory is not None
            self.bundle = await self._bundle_factory()
        return self.bundle

    @property
    def bundle_ready(self) -> bool:
        return self.bundle is not None

    async def prewarm(self) -> None:
        """Build the agent bundle ahead of the first turn (best-effort).

        The daemon defers the heavy stack build to the first ``run_turn`` so the
        WS handshake stays instant. Calling this right after the handshake — as a
        fire-and-forget task — overlaps that one-time build with the user speaking
        their first utterance, so the first reply isn't a cold start. A no-op once
        the (shared) bundle exists. Never raises.
        """
        if self.bundle is not None:
            return
        try:
            await self._ensure_bundle()
        except Exception:  # noqa: BLE001 — pre-warm is best-effort
            logger.debug("conversation prewarm failed", exc_info=True)

    # ------------------------------------------------------------------ #
    # Construction                                                         #
    # ------------------------------------------------------------------ #

    @classmethod
    async def resolve(
        cls,
        *,
        store: SessionStore,
        workspace: Path,
        bundle: AgentBundle | None = None,
        bundle_factory: "Callable[[], Awaitable[AgentBundle]] | None" = None,
        origin: str = "cli",
        resume_id: str | None = None,
        continue_latest: bool = False,
        agent_path: str = "cli",
        recursion_limit: int = 1000,
        task: str = "(interactive)",
        bookkeep: bool = True,
    ) -> tuple["ConversationService", bool]:
        """Resolve (create/resume) the session row and wrap it in a service.

        Returns ``(service, resuming)`` — ``resuming`` is True when an existing
        session was continued (``--resume`` / ``--continue``), mirroring
        :func:`yuyutsava.conversation.sessions.resolve_session`. Pass ``bundle`` for
        an already-built stack (CLI) or ``bundle_factory`` to defer the build to
        the first turn (daemon, so the WS handshake stays instant).
        """
        session, resuming = await resolve_session(
            store,
            workspace=workspace,
            task=task,
            resume_id=resume_id,
            continue_latest=continue_latest,
            origin=origin,
        )
        svc = cls(
            store=store,
            session=session,
            workspace=workspace,
            bundle=bundle,
            bundle_factory=bundle_factory,
            agent_path=agent_path,
            recursion_limit=recursion_limit,
            bookkeep=bookkeep,
        )
        return svc, resuming

    # ------------------------------------------------------------------ #
    # Accessors                                                            #
    # ------------------------------------------------------------------ #

    @property
    def session_id(self) -> str:
        return self.session.id

    @property
    def thread_id(self) -> str:
        return self.session.thread_id

    # ------------------------------------------------------------------ #
    # Turn loop                                                            #
    # ------------------------------------------------------------------ #

    async def run_turn(
        self,
        text: str,
        *,
        files: Sequence[FilePointer] = (),
        on_event: EventSink,
        ask_handler: AskHandler | None = None,
        run_name: str = "conversation",
        keep_full_payloads: bool = True,
        recursion_limit: int | None = None,
        modality: str = "text",
        resume_value: object | None = None,
        retry: bool = False,
        attended: bool = True,
    ) -> str:
        """Run one user turn end-to-end, returning the final assistant text.

        Each :class:`StreamEvent` is forwarded to ``on_event`` in arrival order
        (the terminating ``final`` event included, so renderers can close their
        stream). A session is named and previewed when its turn starts; its message
        counter is coalesced and flushed when the turn ends.

        ``files`` are what the user gave with *text*, from
        :class:`~yuyutsava.attachments.store.AttachmentStore`. The message keeps
        pointers to them, never their bytes.

        ``resume_value`` answers an interrupt this conversation was parked on
        when a *previous* daemon process died: no new user message is sent, the
        graph simply continues from its checkpoint with that decision. ``text``
        is ignored in that case (and bookkeeping skips the empty preview).

        ``retry`` is the user's Retry: nothing is sent, and the model runs again
        on the history as it stands (:func:`~.recovery.retry_last_turn`).
        ``text`` is ignored here too.

        ``attended`` says whoever gets ``on_event`` can answer a ``model_trouble``
        event. False for a front with no one at it, such as a piped terminal: a
        failing model is then waited for, and fails the turn.
        """
        self._turns_ran += 1
        # Before the bundle, which can take seconds on a first turn: a chat is
        # listed from its first message, not from the end of its first answer, or
        # one left running can't be found again.
        if self._ticker is not None and resume_value is None and (text or files):
            await self._introduce(text or ", ".join(file.name for file in files))
        bundle = await self._ensure_bundle()
        launches = getattr(bundle, "launches", None)
        if launches is not None:  # what this turn starts belongs together
            launches.begin_turn(self.thread_id)
        # Tools that arrived since the last turn — an MCP server that came up
        # after the chat opened — join now, between turns: one turn, one graph.
        refresh = getattr(bundle, "refresh_agent", None)  # any bundle-shaped object may be given
        if refresh is not None and (fresh := refresh()) is not None:
            bundle.agent = fresh

        # No turn ever starts from a history the model will not continue from.
        # This is what makes "send now" work everywhere without each front
        # implementing it: a front cancels its turn however it likes, and the
        # next turn — from any front — repairs before it sends. Subagents come
        # free, because a cancelled `task` call leaves its fabricated result in
        # the *parent's* history, which is the history being repaired here.
        #
        # ``close_turn`` is off when resuming: that turn is still the model's to
        # finish, so declaring it interrupted would be a lie. When starting a
        # new turn it is on, and it is the half that was missing — cancelling a
        # run left the assistant's turn hanging open and the next user message
        # landed straight after a tool result.
        #
        # A retry does its own repair: the closing note the pre-turn repair would
        # keep is exactly what it removes.
        if not retry:
            await repair_before_turn(
                bundle.agent,
                self.thread_id,
                on_event,
                close_turn=resume_value is None,
            )

        async def _drive(
            user_text: str | BaseMessage | list[BaseMessage] | None, resume: object | None
        ) -> tuple[str, int]:
            """One pass of the graph. Returns ``(final_text, steps)``."""
            final_text = ""
            step_count = 0
            async for ev in astream_agent_iter(
                bundle.agent,
                user_text,
                thread_id=self.thread_id,
                recursion_limit=recursion_limit or self.recursion_limit,
                ask_handler=ask_handler,
                run_name=run_name,
                agent_path=self.agent_path,
                keep_full_payloads=keep_full_payloads,
                modality=modality,
                resume_value=resume,
                recovering=True,
            ):
                if ev.kind == "final":
                    final_text = ev.data.get("text", "") or final_text
                else:
                    step_count += 1
                result = on_event(ev)
                if result is not None:
                    await result
            return final_text, step_count

        said = self._to_say(bundle, text, files, alone=retry or resume_value is not None)

        async def _answered() -> tuple[str, int]:
            if retry:
                # The empty-turn ladder included; the preview keeps the user's message.
                return await retry_last_turn(bundle.agent, self.thread_id, on_event, _drive)
            final, steps = await _drive(said, resume_value)
            if not final:
                final, extra = await recover_empty_turn(
                    bundle.agent, self.thread_id, on_event, _drive
                )
                steps += extra
            return final, steps

        async def _tell(case: dict[str, Any]) -> None:
            await emit(on_event, StreamEvent("model_trouble", case))

        watched = (
            model_desk().attended(self.thread_id, _tell) if attended else contextlib.nullcontext()
        )
        try:
            with watched:
                try:
                    final, steps = await _answered()
                except ModelGaveUp as gave_up:
                    final, steps = await stopped_waiting(on_event, gave_up), 0
        finally:
            await self._settle_inbox(bundle)

        if self._ticker is not None and resume_value is None:
            await self._count(steps)
        return final

    def _to_say(
        self, bundle: AgentBundle, text: str, files: Sequence[FilePointer], *, alone: bool
    ) -> str | BaseMessage | list[BaseMessage]:
        """What a turn sends: the user's words, and before them what waits in the inbox.

        In that order, so that what the user says now is the last thing the model reads.
        *alone* is a turn that sends nothing: the inbox waits for the next step.
        """
        said = message_with_files(text, files, id=str(uuid.uuid4())) if files else text
        inbox = getattr(bundle, "inbox", None)
        if inbox is None or alone:
            return said
        arrived = [arrival.message for arrival in inbox.take(self.thread_id)]
        if not arrived:
            return said
        return [*arrived, *([_as_message(said)] if text or files else [])]

    async def _settle_inbox(self, bundle: AgentBundle) -> None:
        """Put back what this turn was given and stopped before it was saved."""
        inbox = getattr(bundle, "inbox", None)
        if inbox is None or not inbox.has_given(self.thread_id):
            return
        try:
            state = await bundle.agent.aget_state({"configurable": {"thread_id": self.thread_id}})
            saved = {m.id for m in (state.values or {}).get("messages", [])}
        except Exception:  # noqa: BLE001 — heard twice is better than never
            logger.warning("reading what was saved failed", exc_info=True)
            saved = set()
        inbox.settle(self.thread_id, saved)

    async def _count(self, steps: int) -> None:
        """Count the turn."""
        assert self._ticker is not None
        try:
            await self._ticker.tick(max(steps, 1))
        except Exception:  # noqa: BLE001 — bookkeeping never breaks a turn
            logger.debug("turn bookkeeping failed", exc_info=True)

    async def _introduce(self, text: str) -> None:
        """Preview the turn, and name a session that has no title yet."""
        preview = (text or "").strip().replace("\n", " ")
        try:
            if preview:
                await self.store.touch(self.session.id, task_preview=preview)
            if not self.session.title:
                # Name the session after its first user message — set-once
                # (the store's WHERE title='' guard keeps it race-safe).
                title = derive_session_title(text)
                if title:
                    await self.store.set_title_if_empty(self.session.id, title)
                    self.session = dataclasses.replace(self.session, title=title)
        except Exception:  # noqa: BLE001 — bookkeeping never breaks a turn
            logger.debug("turn bookkeeping failed", exc_info=True)

    # ------------------------------------------------------------------ #
    # Lifecycle                                                            #
    # ------------------------------------------------------------------ #

    # Below this age, an unused session survives a disconnect instead of being
    # discarded — long enough for a client to recover from a transient first-
    # connection drop (network blip, panel re-render) and actually resume the
    # SAME session it just cached as its reconnect target, instead of the id
    # being deleted out from under it and every reconnect failing forever.
    _DISCARD_GRACE_SEC = 10.0

    async def discard_if_unused(self) -> bool:
        """Delete this session row iff no turn ever ran on it AND it's past
        the grace window.

        Returns True if the row was discarded. Lets a transport drop a session
        that was opened (tab/overlay connect) but never used, instead of leaving
        an empty row cluttering the Sessions history. Safe: it only deletes a
        session with zero turns — anything the user actually said keeps the
        row. Bookkeeping is skipped for a discarded session.
        """
        if self._turns_ran > 0:
            return False
        if time.time() - self.session.created_at < self._DISCARD_GRACE_SEC:
            return False
        try:
            await self.store.delete(self.session.id)
            return True
        except Exception:  # noqa: BLE001 — cleanup is best-effort
            logger.debug("discard_if_unused: delete failed", exc_info=True)
            return False

    async def finish(self, status: str = "done") -> None:
        """Flush final bookkeeping and mark the session ``done``/``crashed``."""
        if self._ticker is not None:
            try:
                await self._ticker.flush_final(
                    memory_files_count=count_memory_files(self.workspace)
                )
            except Exception:  # noqa: BLE001 — finish bookkeeping must not mask the turn's result
                logger.debug("final bookkeeping flush failed", exc_info=True)
        try:
            await self.store.update_status(self.session.id, status)
        except Exception:  # noqa: BLE001 — finish bookkeeping must not mask the turn's result
            logger.debug("update_status on finish failed", exc_info=True)

    async def new_session(self, *, task: str = "(interactive)", origin: str = "cli") -> Session:
        """Rotate to a fresh session row + thread_id in-process (CLI ``/new``)."""
        try:
            await self.store.update_status(self.session.id, "done")
        except Exception:  # noqa: BLE001 — the old row's status must not block /new
            logger.debug("marking session %s done failed", self.session.id, exc_info=True)
        session, _ = await resolve_session(
            self.store,
            workspace=self.workspace,
            task=task,
            resume_id=None,
            continue_latest=False,
            origin=origin,
        )
        self.session = session
        if self._ticker is not None:
            self._ticker = CoalescedTicker(self.store, session.id)
        return session
