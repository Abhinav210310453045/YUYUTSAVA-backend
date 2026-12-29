"""HTTP endpoints for persistent CLI sessions.

Backed by the same session store the CLI writes to — the SQLite twin (shared
via WAL) in zero-config mode, or the Postgres ``sessions`` table when
``YUYUTSAVA_STORAGE_BACKEND=postgres`` (then the index JOINs threads/tasks/
usage). The store is the daemon's (``app.state.session_store``, pooled on
Postgres).

The message-history endpoints let a resumed UI/voice conversation re-render its
past turns and replay the agent's spoken audio. Both read the verbatim
``transcript_messages``; the spoken clips come from ``voice_messages``.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from langchain_core.messages import ToolMessage

from yuyutsava.artifacts.events import ARTIFACT_EVENT
from yuyutsava.core.app_context import AppContext
from yuyutsava.core.purge import purge_session
from yuyutsava.core.tool_result import is_tool_error, tool_preview
from yuyutsava.daemon.web.deps import get_feedback_store, get_session_store, get_visual_store
from yuyutsava.daemon.web.schemas.session import SessionOut, SessionPatch
from yuyutsava.llm.quirks.attached_files import described, pointers_in, text_without_lines
from yuyutsava.ports.tool_events import ToolEventRegistry
from yuyutsava.storage.sessions import (
    SessionNotFound,
)
from yuyutsava.text import is_internal, thinking_count, thinking_text
from yuyutsava.visuals.events import IMAGE_EVENT

logger = logging.getLogger("yuyutsava.daemon.web.routers.sessions")

router = APIRouter(tags=["sessions"])

# A long chat holds hundreds of tool results, and the history loads in one piece.
_TOOL_TEXT_CHARS = 4000
_SHORTENED = " …[shortened]"


@router.get("/sessions", response_model=list[SessionOut], summary="List persisted sessions")
async def list_sessions(
    request: Request,
    workspace: str | None = Query(None, description="Filter to a single workspace path"),
    origin: str | None = Query(
        None, description="Filter by interface that created the session: 'cli', 'ui' or 'voice'"
    ),
    limit: int = Query(50, ge=1, le=500),
    cursor: float | None = Query(
        None, description="updated_at of the last row of the previous page (keyset pagination)"
    ),
    pinned: bool | None = Query(None, description="Only pinned conversations, or only others"),
    store=Depends(get_session_store),
) -> list[SessionOut]:
    ws = Path(workspace).resolve() if workspace else None
    rows = await store.list(workspace=ws, origin=origin, limit=limit, cursor=cursor, pinned=pinned)
    return with_live_state(request, [SessionOut.from_session(s) for s in rows])


def with_live_state(request: Request, sessions: list[SessionOut]) -> list[SessionOut]:
    """*sessions*, each saying whether a turn is running on it and whether it waits on an answer.

    Asks come from the registry, not the run: an ask outlives a daemon restart, and
    the run that raised it does not.
    """
    state = request.app.state
    manager = getattr(state, "conversation_manager", None)
    registry = getattr(state, "ask_registry", None)
    waiting = {ask.get("thread_id") for ask in registry.pending()} if registry else set()
    for session in sessions:
        session.running = (
            manager is not None and manager.turns.active(session.thread_id) is not None
        )
        session.needs_you = session.thread_id in waiting
    return sessions


@router.get("/sessions/{session_id}", response_model=SessionOut, summary="Fetch one session")
async def get_session(session_id: str, store=Depends(get_session_store)) -> SessionOut:
    try:
        return SessionOut.from_session(await store.get(session_id))
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail=f"no session with id {session_id!r}") from exc


def _extract_text(content: object) -> str:
    """Flatten a LangChain message ``content`` (str or content-block list) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return ""


def _bubble(role: str, text: str, seq: int, ts: float) -> dict:
    """One text chat bubble, in the shape the UI maps straight onto a bubble."""
    return {
        "role": role,
        "text": text,
        "modality": "text",
        "has_audio": False,
        "audio_url": None,
        "seq": seq,
        "ts": ts,
    }


def _voice_history(session_id: str, rows: list) -> list[dict]:
    """A voice session's turns, each stored clip addressable by URL."""
    return [
        {
            "role": m.role,
            "text": m.text,
            "modality": m.modality,
            "has_audio": m.has_audio,
            "audio_url": (f"/sessions/{session_id}/audio/{m.seq}" if m.has_audio else None),
            "seq": m.seq,
            "ts": m.created_ts,
        }
        for m in rows
    ]


def _shortened(value: object) -> object:
    """*value* with any long string cut to the history's limit."""
    if isinstance(value, str):
        return value if len(value) <= _TOOL_TEXT_CHARS else value[:_TOOL_TEXT_CHARS] + _SHORTENED
    if isinstance(value, dict):
        return {k: _shortened(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shortened(v) for v in value]
    return value


def _shortened_body(body: str) -> str:
    """A tool's output cut to the limit, staying valid JSON when it was JSON.

    The app reads a line count or a result count out of the structure, and a
    body cut mid-string could not be parsed at all.
    """
    if len(body) <= _TOOL_TEXT_CHARS:
        return body
    try:
        parsed = json.loads(body)
    except ValueError:
        return str(_shortened(body))
    return json.dumps(_shortened(parsed), ensure_ascii=False)


def _thinking_events(data: dict) -> list[dict]:
    """What an assistant message thought, in the live ``thinking_done`` frame's shape.

    No seconds: nothing kept the time.
    """
    message = SimpleNamespace(
        content=data.get("content"),
        additional_kwargs=data.get("additional_kwargs"),
        usage_metadata=data.get("usage_metadata"),
    )
    tokens, exact = thinking_count(message)
    if not tokens:
        return []
    text = thinking_text(message.content, message.additional_kwargs)
    return [{"kind": "thinking", "text": _shortened(text), "tokens": tokens, "exact": exact}]


def _tool_call_events(data: dict) -> list[dict]:
    """What an assistant message called, in the live ``tool_call`` frame's shape."""
    return [
        {
            "kind": "tool_call",
            "id": call.get("id"),
            "name": call.get("name", "?"),
            "args": _shortened(call.get("args", {})),
        }
        for call in data.get("tool_calls") or []
    ]


def _tool_result_event(data: dict) -> dict:
    """A stored tool result, in the live ``tool_result`` frame's shape."""
    body = _extract_text(data.get("content", ""))
    call_id = data.get("tool_call_id") or ""
    status = "error" if data.get("status") == "error" else "success"
    return {
        "kind": "tool_result",
        "id": call_id,
        "name": data.get("name") or "tool",
        "preview": tool_preview(body),
        "full": _shortened_body(body),
        "error": is_tool_error(ToolMessage(body, tool_call_id=call_id, status=status), body),
    }


#: What the live turn showed inside its reply, read from the tools' own results. The
#: rows carry them as ``images`` and ``artifacts``.
_SHOWN = ToolEventRegistry((IMAGE_EVENT, ARTIFACT_EVENT))


def _transcript_history(rows: list, *, tools: bool = False) -> list[dict]:
    """A text session's human and assistant prose, with pictures and artifacts attached.

    What tool calls made attaches to the assistant prose that FOLLOWS them —
    mirroring the live stream, where the ``image`` and ``artifact`` events land on
    the turn's streaming bubble alongside its final text. When the producing turn
    had no prose, it gets a text-less assistant bubble of its own rather than
    being misattributed to a later turn.

    With *tools*, each assistant row also carries the calls it made and their
    results as ``events``, shaped like the live frames, and a turn of tool calls
    alone keeps a text-less row, so a reopened chat shows the steps of a live one.
    """
    messages: list[dict] = []
    pending: dict[str, list[dict]] = {}

    def _flush(seq: int, ts: float) -> None:
        messages.append({**_bubble("assistant", "", seq, ts), **pending})
        pending.clear()

    for m in rows:
        data = m.content.get("data", {}) if isinstance(m.content, dict) else {}
        if m.type == "tool":
            made = _SHOWN.event_for(str(data.get("name", "")), _extract_text(data.get("content")))
            if made is not None:
                kind, payload = made
                pending.setdefault(f"{kind}s", []).append(payload)
            if tools and messages and messages[-1]["role"] == "assistant":
                messages[-1].setdefault("events", []).append(_tool_result_event(data))
            continue
        if m.type not in ("human", "ai"):
            continue  # skip system messages — not chat bubbles
        if is_internal(data.get("additional_kwargs")):
            continue  # a repair note or retry nudge: said to the model, not by or to the user
        files = pointers_in(data.get("additional_kwargs"))
        text = text_without_lines(_extract_text(data.get("content", "")), files)
        if m.type == "human" and pending:
            _flush(m.seq, m.created_ts)
        steps = (
            [*_thinking_events(data), *_tool_call_events(data)] if tools and m.type == "ai" else []
        )
        if not text.strip() and not steps and not files:
            continue  # tool-call-only ai turns carry no prose
        row = _bubble("user" if m.type == "human" else "assistant", text, m.seq, m.created_ts)
        if steps:
            row["events"] = steps
        if files:
            row["files"] = [described(pointer) for pointer in files]
        if m.type == "ai" and pending:
            row.update(pending)
            pending.clear()
        messages.append(row)
    if pending and rows:
        _flush(rows[-1].seq, rows[-1].created_ts)
    return messages


def _attach_voice_clips(messages: list[dict], voice_rows: list, session_id: str) -> None:
    """Give each assistant bubble its stored spoken reply back.

    Mixed text+voice chats (a tinker card, the master chat with the mic) keep
    their prose in the transcript but their spoken replies in voice_messages.
    Matched by the turn's final text, each clip used once, in order, so a
    reopened thread can still ▶ replay what the agent said.
    """
    for v in voice_rows:
        if v.role != "assistant" or not v.has_audio:
            continue
        vtext = (v.text or "").strip()
        if not vtext:
            continue  # never match the text-less artifact-only rows
        for m in messages:
            if m["role"] == "assistant" and not m["has_audio"] and m["text"].strip() == vtext:
                m["has_audio"] = True
                m["audio_url"] = f"/sessions/{session_id}/audio/{v.seq}"
                m["modality"] = "audio"
                break


@router.patch("/sessions/{session_id}", response_model=SessionOut, summary="Rename or pin a chat")
async def update_session(
    session_id: str, body: SessionPatch, request: Request, store=Depends(get_session_store)
) -> SessionOut:
    try:
        if body.title is not None:
            await store.rename(session_id, body.title)
        if body.pinned is not None:
            await store.set_pinned(session_id, body.pinned)
        session = await store.get(session_id)
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail=f"no session with id {session_id!r}") from exc
    return with_live_state(request, [SessionOut.from_session(session)])[0]


@router.get("/sessions/{session_id}/messages", summary="Conversation history for resume/replay")
async def get_session_messages(
    session_id: str, request: Request, store=Depends(get_session_store), tools: bool = False
) -> dict:
    """Return the ordered conversation turns so a resumed chat re-renders.

    The human/ai messages come from the verbatim transcript, each spoken reply with
    the ``audio_url`` of its stored clip. A voice session with no transcript returns
    its ``voice_messages`` rows, which hold what was said and nothing else. Either way
    the shape is a flat ``messages`` list the UI can map straight onto bubbles.

    ``tools=true`` adds each turn's tool calls and results.
    """
    try:
        session = await store.get(session_id)
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail=f"no session with id {session_id!r}") from exc

    thread_id = session.thread_id
    voice_store = getattr(request.app.state, "voice_store", None)
    transcript_store = getattr(request.app.state, "transcript_store", None)
    messages: list[dict] = []
    if transcript_store is not None:
        messages = _transcript_history(await transcript_store.list_messages(thread_id), tools=tools)
    voice_rows: list = []
    if voice_store is not None:
        # Best-effort: history renders text-only if the voice surface is unavailable.
        try:
            voice_rows = await voice_store.list_messages(thread_id)
        except Exception:  # noqa: BLE001 — clips decorate the history; it loads without them
            logger.warning("sessions: voice clips for %s unavailable", thread_id, exc_info=True)
    if session.origin == "voice" and not messages:
        messages = _voice_history(session_id, voice_rows)
    else:
        _attach_voice_clips(messages, voice_rows, session_id)

    return {"session_id": session_id, "origin": session.origin, "messages": messages}


@router.get("/sessions/{session_id}/audio/{seq}", summary="Serve a turn's TTS audio clip")
async def get_session_audio(
    session_id: str, seq: int, request: Request, store=Depends(get_session_store)
) -> FileResponse:
    try:
        session = await store.get(session_id)
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail=f"no session with id {session_id!r}") from exc

    voice_store = getattr(request.app.state, "voice_store", None)
    if voice_store is None:
        raise HTTPException(status_code=404, detail="voice history not available")
    msg = await voice_store.get_message(session.thread_id, seq)
    if msg is None or not msg.audio_blob_path or not os.path.exists(msg.audio_blob_path):
        raise HTTPException(status_code=404, detail="no audio for that turn")
    return FileResponse(msg.audio_blob_path, media_type="audio/wav")


async def _stop_turn(request: Request, sessions: Any, session_id: str) -> None:
    """End any turn running on *session_id*, and wait until it has."""
    manager = getattr(request.app.state, "conversation_manager", None)
    if manager is None:
        return
    try:
        session = await sessions.get(session_id)
    except SessionNotFound:
        return  # the purge answers for it
    await manager.turns.cancel_and_wait(session.thread_id)


@router.delete("/sessions/{session_id}", summary="Delete a session + all its data")
async def delete_session(
    session_id: str,
    request: Request,
    sessions=Depends(get_session_store),
    visuals=Depends(get_visual_store),
    feedback=Depends(get_feedback_store),
) -> dict[str, int]:
    """Purge every row + file tied to the session (checkpoints, transcript,
    artifacts, summaries, voice history + audio blobs, tasks, usage,
    proposals/decisions, interrupts, and the ephemeral memories), then the
    session row itself. See :func:`yuyutsava.core.purge.purge_session` for the
    full teardown + atomicity model.

    Hands over the daemon's own stores, including its already-open events store
    rather than letting the purge construct a second one per request. A turn still
    running on it stops first, or it would go on writing to what was just removed.
    """
    await _stop_turn(request, sessions, session_id)
    ctx = AppContext(
        session_store=sessions,
        visual_store=visuals,
        feedback_store=feedback,
        events_store=getattr(request.app.state, "store", None),
    )
    try:
        report = await purge_session(session_id, ctx=ctx)
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail=f"no session with id {session_id!r}") from exc
    return {
        "deleted": 1,
        "rows_purged": report.total_rows,
        "voice_blobs_deleted": report.voice_blobs_deleted,
    }
