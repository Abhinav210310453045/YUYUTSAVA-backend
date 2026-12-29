"""Files on the next message in the terminal chat: dragged in, typed as a path, or pasted.

Whatever is attached waits until a message is sent, or Enter is pressed on an empty
line. A file the chat's model can't take is named with the reason and left out, and
nothing goes until the user has seen that.
"""

from __future__ import annotations

import asyncio
import mimetypes
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageGrab

from yuyutsava.ansi import DIM, OK, RESET, WARN
from yuyutsava.attachments.store import MAX_ATTACHMENT_BYTES, Attachment, attachment_store
from yuyutsava.llm.media import IMAGE, KINDS, limits
from yuyutsava.llm.quirks.attached_files import FilePointer
from yuyutsava.llm.selection import TaskModels
from yuyutsava.llm.target import ModelTarget
from yuyutsava.platform.dropped import split_dropped
from yuyutsava.storage.models import Session
from yuyutsava.storage.sessions.store import SessionStore

#: Above this, copying and shrinking take long enough to say so.
_SLOW_BYTES = 8_000_000
_PLURAL = {"image": "images", "audio": "audio", "video": "video", "pdf": "PDFs"}


@dataclass(frozen=True)
class Outgoing:
    """What a line turned into."""

    text: str = ""
    files: tuple[FilePointer, ...] = ()
    #: False when the line only attached something, so there is nothing to send yet.
    ready: bool = True


def _is_media(path: Path) -> bool:
    mime = mimetypes.guess_type(path.name)[0] or ""
    return mime == "application/pdf" or mime.split("/")[0] in KINDS


def _tell(line: str) -> None:
    print(line, file=sys.stderr)


class TerminalFiles:
    """The files waiting for the next message of one terminal chat."""

    def __init__(
        self,
        session: Callable[[], Session],
        models: TaskModels,
        sessions: SessionStore,
        tell: Callable[[str], None] = _tell,
    ) -> None:
        self._session = session
        self._models = models
        self._sessions = sessions
        self._store = attachment_store()
        self._tell = tell
        self._held: list[Attachment] = []
        self._text = ""
        self._pasting: asyncio.Task[None] | None = None

    # ─── a line ──────────────────────────────────────────────────────────

    async def take(self, line: str) -> Outgoing | None:
        """What *line* sends. None when it has nothing to do with files."""
        if self._pasting is not None:
            await self._pasting
        named, rest = split_dropped(line)
        paths = [path for path in named if _is_media(path)]
        if line == "/detach":
            await self._drop_all()
            return Outgoing(ready=False)
        if not paths:
            if line.startswith("/") or not (self._held or self._text):
                return None
            return await self._send(line or self._text)
        attached = [await self._attach(path) for path in paths]
        said = line if rest else ""
        if rest and all(attached):
            return await self._send(line)
        self._text = said or self._text
        if self._held or self._text:
            self._ask_for_enter(all(attached))
        return Outgoing(ready=False)

    def _ask_for_enter(self, all_attached: bool) -> None:
        without = "" if all_attached else " without it"
        self._tell(f"  {DIM}Type your message, or press Enter to send{without}.{RESET}")

    async def _send(self, text: str) -> Outgoing:
        self._text = text
        kept: list[Attachment] = []
        for file in self._held:  # again: the chat may have changed model since
            problem = await self._refusal(file, kept)
            if problem:
                self._refuse(file.name, problem)
                await asyncio.to_thread(self._store.remove, file.id)
            else:
                kept.append(file)
        if len(kept) < len(self._held):
            self._held = kept
            if kept or text:
                self._ask_for_enter(False)
            return Outgoing(ready=False)
        thread = self._session().thread_id
        await asyncio.to_thread(self._store.send, thread, [file.id for file in kept])
        self._held, self._text = [], ""
        return Outgoing(text, tuple(file.pointer(file.name) for file in kept))

    async def _drop_all(self) -> None:
        for file in self._held:
            await asyncio.to_thread(self._store.remove, file.id)
        self._tell(f"  {DIM}{'Nothing is attached' if not self._held else 'Taken off'}.{RESET}")
        self._held, self._text = [], ""

    # ─── a file ──────────────────────────────────────────────────────────

    async def _attach(self, path: Path) -> bool:
        try:
            size = path.stat().st_size
            if size > MAX_ATTACHMENT_BYTES:
                return self._refuse(path.name, "It is larger than 2 GB.")
            if size * 2 > await asyncio.to_thread(self._store.room):
                return self._refuse(path.name, "There is not enough space on this disk.")
            if size > _SLOW_BYTES:
                self._tell(f"  {DIM}Getting {path.name} ready …{RESET}")
            copy = await asyncio.to_thread(self._store.incoming)
            await asyncio.to_thread(shutil.copyfile, path, copy)
        except OSError as exc:
            return self._refuse(path.name, f"It could not be read: {exc.strerror}.")
        return await self._add(copy, path.name)

    async def _add(self, copy: Path, name: str) -> bool:
        added = await asyncio.to_thread(self._store.add, copy, name)
        ready = await asyncio.to_thread(self._store.prepare, added.id)
        file = ready.model_copy(update={"name": added.name})
        problem = await self._refusal(file, self._held)
        if problem:
            await asyncio.to_thread(self._store.remove, file.id)
            return self._refuse(name, problem)
        self._held.append(file)
        self._tell(f"  {OK}✓{RESET} Attached {name}")
        return True

    def _refuse(self, name: str, problem: str) -> bool:
        self._tell(f"  {WARN}!{RESET} {name} is not attached. {problem}")
        return False

    async def _target(self) -> tuple[ModelTarget, str]:
        choice = (await self._sessions.get(self._session().id)).models
        if choice.model:
            return self._models.resolve(choice.model), choice.model
        target = self._models.target("chat")
        return target, target.model

    async def _refusal(self, file: Attachment, others: list[Attachment]) -> str:
        """Why *file* can't go with *others* to the model this chat runs on; empty when it can."""
        if file.state == "failed":
            return file.problem
        target, name = await self._target()
        if file.kind not in self._models.media(target):
            return f"{name} can't take {_PLURAL[file.kind]}."
        most = limits(target)
        if file.kind == IMAGE and sum(f.kind == IMAGE for f in others) >= most.images:
            return f"That is over the limit of {most.images} images."
        if sum(f.sent_size for f in (file, *others)) > most.total_bytes:
            return "It is too large to send" + (" with the others." if others else ".")
        window = self._models.window(target)
        if sum(f.tokens for f in (file, *others)) > window:
            return f"It is too long for {name}. Cut it and attach a part."
        return ""

    # ─── the clipboard ───────────────────────────────────────────────────

    def paste(self) -> None:
        """Attach the picture, or the files, on the clipboard. Called from a key press."""
        if self._pasting is None:
            self._pasting = asyncio.get_running_loop().create_task(self._paste())
            self._pasting.add_done_callback(self._pasted)

    def _pasted(self, _: asyncio.Task[None]) -> None:
        self._pasting = None

    async def _paste(self) -> None:
        try:
            found = await asyncio.to_thread(ImageGrab.grabclipboard)
        except NotImplementedError:
            self._tell(f"  {WARN}!{RESET} To paste images here, install wl-clipboard or xclip.")
            return
        except OSError:
            found = None  # Linux: the clipboard holds something else
        if isinstance(found, Image.Image):
            copy = await asyncio.to_thread(self._store.incoming)
            await asyncio.to_thread(found.save, copy, "PNG")
            await self._add(copy, "Pasted image.png")
            return
        for name in found or ():
            await self._attach(Path(name))
        if not found:
            self._tell(f"  {DIM}There is no image on the clipboard.{RESET}")


__all__ = ["Outgoing", "TerminalFiles"]
