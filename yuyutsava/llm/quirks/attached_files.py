"""Files in a conversation: kept as pointers, put into a request only while they are needed.

A conversation is written to disk again at every step, so a file inside it would be
stored over and over: 1 MB grew a 20-message chat to 82 MB (measured). A message
therefore carries text — one line naming the file and where it is — and a
:class:`FilePointer` beside it (:data:`FILES`). The bytes join a copy of the message in
:func:`with_files`, on the way to the model, and are never stored in the conversation.

## What is sent

Models remember nothing between calls, so whatever one should see goes with every call:

* video, audio and PDFs only while the message they came with is being answered;
* pictures while they are among the newest the limits allow, as they are small;
* a file that is in the conversation twice, once;
* never more than one request may carry (:class:`~yuyutsava.llm.media.MediaLimits`),
  newest first.

Anything else stays as its line, which tells the agent where the file is, so it can
open it again. That also holds for a kind the model does not take, so a conversation
can move from Gemini to Claude with a video in its history.

## Where a file a tool opened goes

Gemini, Claude and Mistral read files inside a tool result. OpenAI's chat format, and
everything that speaks it, allows only text there, so the files follow the results in a
message of their own.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from yuyutsava.llm.media import IMAGE, PDF, MediaLimits
from yuyutsava.text import is_internal

logger = logging.getLogger("yuyutsava.llm.quirks.attached_files")

#: Where a message keeps its pointers: a user's in ``additional_kwargs``, a tool
#: result's in its ``artifact``.
FILES = "yuyutsava_files"

#: How each kind is named to a person or a model.
KIND_WORDS = {"image": "image", "audio": "audio", "video": "video", "pdf": "PDF"}

#: The provider types whose tool results may hold files.
_FILES_IN_TOOL_RESULTS = frozenset({"vertex", "google", "anthropic", "bedrock", "mistral"})

#: What is assumed for a conversation before anyone knows its model.
_ANY_MODEL = MediaLimits(total_bytes=40_000_000)


@dataclass(frozen=True)
class FilePointer:
    """One file of a conversation: what it is, and where its bytes are."""

    id: str
    kind: str
    name: str
    #: The file as it was given.
    path: str
    #: The copy a model is sent, made to fit.
    sent: str
    mime: str
    #: Of the copy sent, in bytes.
    size: int
    #: About what it costs to send, in tokens.
    tokens: int = 0

    def line(self) -> str:
        """The line that stands for the file in the text of its message."""
        return f"[Attached {KIND_WORDS.get(self.kind, 'file')} {self.name}, {self.path}]"

    def as_dict(self) -> dict[str, Any]:
        """The pointer as a message stores it."""
        return asdict(self)


def described(pointer: FilePointer) -> dict[str, Any]:
    """What a screen needs to show a file: the app asks for its bytes by id."""
    shown = ("id", "kind", "name", "tokens")
    return {name: getattr(pointer, name) for name in shown}


_FIELDS = frozenset(f.name for f in fields(FilePointer))


def files_field(pointers: Sequence[FilePointer]) -> dict[str, Any]:
    """The mapping to put in a message's ``additional_kwargs`` or ``artifact``."""
    return {FILES: [pointer.as_dict() for pointer in pointers]} if pointers else {}


def pointers_in(holder: Any) -> list[FilePointer]:
    """The pointers in an ``additional_kwargs`` or ``artifact``; none in anything else."""
    found = holder.get(FILES) if isinstance(holder, Mapping) else None
    pointers = []
    for item in found or ():
        try:
            pointers.append(FilePointer(**{k: v for k, v in item.items() if k in _FIELDS}))
        except (AttributeError, TypeError):
            logger.debug("a file pointer this version cannot read: %r", item)
    return pointers


def message_with_files(text: str, pointers: Sequence[FilePointer], *, id: str) -> HumanMessage:
    """What a user wrote and the files they gave with it."""
    lines = "\n".join(pointer.line() for pointer in pointers)
    return HumanMessage(
        content="\n\n".join(part for part in (text, lines) if part),
        id=id,
        additional_kwargs=files_field(pointers),
    )


def text_without_lines(text: str, pointers: Sequence[FilePointer]) -> str:
    """*text* as its user wrote it: the lines :func:`message_with_files` added taken off."""
    lines = "\n".join(pointer.line() for pointer in pointers)
    return text.removesuffix(lines).rstrip() if lines else text


def _files_of(message: BaseMessage) -> list[FilePointer]:
    if isinstance(message, ToolMessage):
        return pointers_in(message.artifact)
    if isinstance(message, HumanMessage):
        return pointers_in(message.additional_kwargs)
    return []


def _turn_start(messages: Sequence[BaseMessage]) -> int:
    """Where the message being answered is; notes to the model do not start a turn."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, HumanMessage) and not is_internal(message.additional_kwargs):
            return index
    return 0


def _newest_first(messages: Sequence[BaseMessage]) -> Iterator[tuple[int, FilePointer]]:
    for index in range(len(messages) - 1, -1, -1):
        for pointer in _files_of(messages[index]):
            yield index, pointer


def _to_send(
    messages: Sequence[BaseMessage], kinds: frozenset[str] | None, limits: MediaLimits
) -> dict[int, list[FilePointer]]:
    """The files that go with a request, by the message each belongs to."""
    start = _turn_start(messages)
    chosen: dict[int, list[FilePointer]] = {}
    seen: set[str] = set()
    room, pictures = limits.total_bytes, limits.images
    for index, pointer in _newest_first(messages):
        if pointer.id in seen or (kinds is not None and pointer.kind not in kinds):
            continue
        if pointer.kind != IMAGE and index < start:
            continue
        if pointer.size > room or (pointer.kind == IMAGE and pictures == 0):
            continue
        seen.add(pointer.id)
        room -= pointer.size
        pictures -= pointer.kind == IMAGE
        chosen.setdefault(index, []).append(pointer)
    return chosen


def file_tokens(messages: Sequence[BaseMessage]) -> int:
    """About how many tokens the files sent with *messages* take."""
    chosen = _to_send(messages, None, _ANY_MODEL)
    return sum(pointer.tokens for pointers in chosen.values() for pointer in pointers)


def file_tokens_released(messages: Sequence[BaseMessage]) -> int:
    """File tokens the last reply was charged for that the next call no longer sends."""
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], AIMessage):
            return max(0, file_tokens(messages[:index]) - file_tokens(messages))
    return 0


def has_files(messages: Sequence[BaseMessage]) -> bool:
    """Whether any of *messages* came with a file."""
    return any(_files_of(message) for message in messages)


def _block(pointer: FilePointer, provider_type: str) -> dict[str, Any] | None:
    """*pointer*'s bytes as a content block; ``None`` when the file is gone."""
    try:
        data = base64.b64encode(Path(pointer.sent).read_bytes()).decode("ascii")
    except OSError:
        logger.warning("an attached file is gone: %s", pointer.sent)
        return None
    if provider_type == "mistral":
        # Its SDK passes a tool result on as it is, so the block is already Mistral's.
        url = f"data:{pointer.mime};base64,{data}"
        return {"type": "image_url", "image_url": {"url": url}}
    block = {
        "type": "file" if pointer.kind == PDF else pointer.kind,
        "base64": data,
        "mime_type": pointer.mime,
    }
    if pointer.kind == PDF and provider_type not in _FILES_IN_TOOL_RESULTS:
        block["filename"] = pointer.name  # OpenAI refuses a PDF without one
    elif pointer.kind == PDF and provider_type == "bedrock":
        block["name"] = pointer.id  # required, and only letters, digits and hyphens
    return block


def _with_blocks(message: BaseMessage, blocks: list[dict[str, Any]], note: str) -> BaseMessage:
    content = message.content
    parts = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
    if note:
        parts.append({"type": "text", "text": note})
    return message.model_copy(update={"content": [*parts, *blocks]})


def _cannot_take(message: BaseMessage, kinds: frozenset[str]) -> str:
    """What to tell a model about the files it is not given because of their kind."""
    refused = [p for p in _files_of(message) if p.kind not in kinds]
    if not refused:
        return ""
    names = ", ".join(p.name for p in refused)
    words = " or ".join(dict.fromkeys(KIND_WORDS.get(p.kind, p.kind) for p in refused))
    return f"[You cannot be sent {words}, so you have not seen {names}. Say so if it matters.]"


def with_files(
    messages: Sequence[BaseMessage],
    *,
    kinds: frozenset[str],
    limits: MediaLimits,
    provider_type: str,
) -> list[BaseMessage]:
    """*messages* with the files a model is to see in them. Reads the files: call off the loop.

    *kinds* are those the model takes and *provider_type* its route, which decides
    where a file opened by a tool may go.
    """
    chosen = _to_send(messages, kinds, limits)
    start = _turn_start(messages)
    inside = provider_type in _FILES_IN_TOOL_RESULTS
    out: list[BaseMessage] = []
    waiting: list[dict[str, Any]] = []
    for index, message in enumerate(messages):
        if waiting and not isinstance(message, ToolMessage):
            out.append(_opened(waiting))
            waiting = []
        found = (_block(pointer, provider_type) for pointer in chosen.get(index, ()))
        blocks = [block for block in found if block is not None]
        note = _cannot_take(message, kinds) if index >= start else ""
        if isinstance(message, ToolMessage) and not inside:
            waiting.extend(blocks)
            blocks = []
        out.append(_with_blocks(message, blocks, note) if blocks or note else message)
    if waiting:
        out.append(_opened(waiting))
    return out


def _opened(blocks: list[dict[str, Any]]) -> HumanMessage:
    return HumanMessage(content=[{"type": "text", "text": "[What you just opened:]"}, *blocks])


__all__ = [
    "FILES",
    "KIND_WORDS",
    "FilePointer",
    "described",
    "file_tokens",
    "file_tokens_released",
    "files_field",
    "has_files",
    "message_with_files",
    "pointers_in",
    "text_without_lines",
    "with_files",
]
