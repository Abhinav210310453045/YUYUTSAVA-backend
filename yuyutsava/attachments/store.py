"""One copy of each attached file on disk, however many messages and chats use it.

A file lives in ``blobs/attachments/<id>/``, where the id is a fingerprint of its
bytes, so the same file attached twice is the same folder:

* the original, under the name it was first given;
* ``sent.*``, the smaller copy a model is sent, when the original does not fit;
* ``record.json`` — what is known about it (:class:`Attachment`);
* ``used-by/`` — one empty file per chat that sent it.

The folder goes when the last chat using it is deleted. One nobody sent goes when it is
removed from the text box, or after a day.

A file the agent opens itself (:meth:`AttachmentStore.look_at`) is not copied: the
record points at the file where it is, and only a shrunk copy is stored. The
conversation needs it for that answer alone, so it goes after a week.

Everything here blocks: call it off the event loop.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import threading
import time
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, ValidationError
from ulid import ULID

from yuyutsava.attachments.child import AttachmentError, FitJob
from yuyutsava.llm.quirks.attached_files import FilePointer
from yuyutsava.storage.paths import blobs_dir

logger = logging.getLogger("yuyutsava.attachments.store")

_RECORD = "record.json"
_USED_BY = "used-by"
#: Uploads still arriving. The dot keeps it apart from the fingerprints.
_INCOMING = ".incoming"

#: The largest file taken. Bigger ones would fill the disk before they could be shrunk.
MAX_ATTACHMENT_BYTES = 2 * 1024**3

#: How long a file nobody sent is kept, and one the agent opened.
UNSENT_TTL_SEC = 24 * 3600
LOOKED_AT_TTL_SEC = 7 * 24 * 3600

_ID = re.compile(r"[0-9a-f]{32}")
_CHUNK = 1024 * 1024


class Attachment(BaseModel):
    """What is known about one attached file."""

    id: str
    name: str
    path: str
    size: int
    state: Literal["working", "ready", "failed"] = "working"
    #: Why it cannot be used, when it failed.
    problem: str = ""
    kind: str = ""
    sent: str = ""
    mime: str = ""
    sent_size: int = 0
    tokens: int = 0
    seconds: float | None = None
    pages: int | None = None
    #: Whether the original is kept here, rather than read where the agent found it.
    kept: bool = True

    def pointer(self, name: str = "") -> FilePointer:
        """What a message keeps of it, under the *name* it was given this time."""
        return FilePointer(
            id=self.id,
            kind=self.kind,
            name=name or self.name,
            path=self.path,
            sent=self.sent,
            mime=self.mime,
            size=self.sent_size,
            tokens=self.tokens,
        )


def safe_filename(name: str | None) -> str:
    """The last part of *name*, in characters every file system takes; never empty or hidden."""
    base = re.split(r"[/\\]", name or "")[-1]
    return re.sub(r"[^\w.\- ]+", "_", base).strip(" .")[-120:] or "file"


def fingerprint(path: Path) -> str:
    """The id of the file at *path*: the first half of its SHA-256."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()[:32]


class AttachmentStore:
    """The attached files on this computer. One per process; safe to use from any thread."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        self._lock = threading.RLock()
        self._jobs: dict[str, FitJob] = {}
        self._progress: dict[str, float] = {}
        #: Text boxes holding a file they have not sent.
        self._held: Counter[str] = Counter()

    @property
    def root(self) -> Path:
        return self._root or blobs_dir() / "attachments"

    def _folder(self, attachment_id: str) -> Path:
        if not _ID.fullmatch(attachment_id):
            raise KeyError(attachment_id)
        return self.root / attachment_id

    # ─── adding ──────────────────────────────────────────────────────────

    def incoming(self) -> Path:
        """A new path to write an upload to, on the same disk as the store."""
        folder = self.root / _INCOMING
        folder.mkdir(parents=True, exist_ok=True)
        return folder / str(ULID())

    def room(self) -> int:
        """Bytes free on the store's disk."""
        self.root.mkdir(parents=True, exist_ok=True)
        return shutil.disk_usage(self.root).free

    def add(self, upload: Path, name: str | None) -> Attachment:
        """Take over the finished *upload*. :meth:`prepare` then makes it ready to send."""
        attachment_id = fingerprint(upload)
        folder = self._folder(attachment_id)
        with self._lock:
            self._held[attachment_id] += 1
            known = self._read(attachment_id)
            if known is not None and known.kept and known.state != "failed":
                upload.unlink(missing_ok=True)
                os.utime(folder)
                return known.model_copy(update={"name": safe_filename(name)})
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"original-{safe_filename(name)}"
            os.replace(upload, path)
            return self._write(
                Attachment(
                    id=attachment_id,
                    name=safe_filename(name),
                    path=str(path),
                    size=path.stat().st_size,
                )
            )

    def look_at(self, path: Path, *, thread_id: str) -> Attachment:
        """The file at *path*, ready to send, for a chat's agent that opened it.

        Raises :class:`AttachmentError` when no model could be sent it.
        """
        attachment_id = fingerprint(path)
        with self._lock:
            known = self._read(attachment_id)
            if known is None or known.state == "failed":
                self._folder(attachment_id).mkdir(parents=True, exist_ok=True)
                known = self._write(
                    Attachment(
                        id=attachment_id,
                        name=safe_filename(path.name),
                        path=str(path),
                        size=path.stat().st_size,
                        kept=False,
                    )
                )
            elif not known.kept:
                # The same bytes, perhaps from another place than last time.
                moved = {"path": str(path)}
                if Path(known.sent).parent != self._folder(attachment_id):
                    moved["sent"] = str(path)
                known = self._write(known.model_copy(update=moved))
        ready = self.prepare(attachment_id)
        if ready.state != "ready":
            raise AttachmentError(ready.problem)
        self.claim(thread_id, [attachment_id])
        return ready.model_copy(update={"name": safe_filename(path.name)})

    def prepare(self, attachment_id: str) -> Attachment:
        """Make the copy to send, unless there is one; the file as it then stands."""
        with self._lock:
            record = self.get(attachment_id)
            job = self._jobs.get(attachment_id)
            if record.state != "working":
                return record
            if job is None:
                job = self._jobs[attachment_id] = FitJob()
                mine = True
            else:
                mine = False
        if not mine:
            return self._wait(attachment_id)
        try:
            return self._fit(record, job)
        finally:
            with self._lock:
                self._jobs.pop(attachment_id, None)
                self._progress.pop(attachment_id, None)

    def _wait(self, attachment_id: str) -> Attachment:
        while attachment_id in self._jobs:
            time.sleep(0.2)
        return self.get(attachment_id)

    def _fit(self, record: Attachment, job: FitJob) -> Attachment:
        folder = self._folder(record.id)

        def report(at: float) -> None:
            self._progress[record.id] = at

        try:
            fitted = job.run(Path(record.path), folder, report)
        except AttachmentError as exc:
            changed = {"state": "failed", "problem": str(exc)}
        else:
            changed = {
                "state": "ready",
                "kind": fitted.kind,
                "sent": str(fitted.sent),
                "mime": fitted.mime,
                "sent_size": fitted.sent.stat().st_size,
                "tokens": fitted.tokens,
                "seconds": fitted.seconds,
                "pages": fitted.pages,
            }
        with self._lock:
            if not folder.is_dir():
                raise KeyError(record.id)  # removed meanwhile
            return self._write(record.model_copy(update=changed))

    # ─── reading ─────────────────────────────────────────────────────────

    def get(self, attachment_id: str) -> Attachment:
        """The file *attachment_id*; :class:`KeyError` when there is none."""
        found = self._read(attachment_id)
        if found is None:
            raise KeyError(attachment_id)
        return found

    def progress(self, attachment_id: str) -> float:
        """How far along making the copy is, 0 to 1."""
        return self._progress.get(attachment_id, 0.0)

    def _read(self, attachment_id: str) -> Attachment | None:
        try:
            text = (self._folder(attachment_id) / _RECORD).read_text(encoding="utf-8")
            return Attachment.model_validate_json(text)
        except (OSError, ValidationError):
            return None

    def _write(self, record: Attachment) -> Attachment:
        path = self._folder(record.id) / _RECORD
        half = path.with_suffix(".part")
        half.write_text(record.model_dump_json(), encoding="utf-8")
        os.replace(half, path)
        return record

    # ─── who uses it ─────────────────────────────────────────────────────

    def claim(self, thread_id: str, attachment_ids: Iterable[str]) -> list[Attachment]:
        """Record that the chat *thread_id* sent these files; those still here and ready."""
        found = []
        with self._lock:
            for attachment_id in attachment_ids:
                try:
                    record = self.get(attachment_id)
                except KeyError:
                    continue
                if record.state != "ready":
                    continue
                users = self._folder(attachment_id) / _USED_BY
                users.mkdir(exist_ok=True)
                (users / quote(thread_id, safe="")).touch()
                found.append(record)
        return found

    def given_to(self, thread_id: str, path: Path) -> bool:
        """Whether *path* is a file the user of the chat *thread_id* attached there."""
        folder = path.parent
        if folder.parent != self.root or not _ID.fullmatch(folder.name):
            return False
        return (folder / _USED_BY / quote(thread_id, safe="")).exists()

    def send(self, thread_id: str, attachment_ids: Iterable[str]) -> list[Attachment]:
        """:meth:`claim` for files leaving a text box."""
        with self._lock:
            found = self.claim(thread_id, attachment_ids)
            for record in found:
                self._let_go(record.id)
            return found

    def _let_go(self, attachment_id: str) -> None:
        self._held[attachment_id] -= 1
        if self._held[attachment_id] <= 0:
            del self._held[attachment_id]

    def remove(self, attachment_id: str) -> None:
        """Take a file out of a text box; deleted when nothing else uses it."""
        with self._lock:
            self._let_go(attachment_id)
            self._delete_unused(attachment_id)

    def release(self, thread_id: str) -> int:
        """Forget the chat *thread_id*; how many files that deleted."""
        with self._lock:
            deleted = 0
            for folder in self._folders():
                mark = folder / _USED_BY / quote(thread_id, safe="")
                if mark.exists():
                    mark.unlink()
                    deleted += self._delete_unused(folder.name)
            return deleted

    def _delete_unused(self, attachment_id: str) -> bool:
        folder = self._folder(attachment_id)
        if self._held[attachment_id] > 0 or self._used(folder):
            return False
        job = self._jobs.get(attachment_id)
        if job is not None:
            job.stop()
        shutil.rmtree(folder, ignore_errors=True)
        return True

    @staticmethod
    def _used(folder: Path) -> bool:
        users = folder / _USED_BY
        return users.is_dir() and any(users.iterdir())

    def _folders(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return [f for f in self.root.iterdir() if _ID.fullmatch(f.name) and f.is_dir()]

    def sweep(self, now: float | None = None) -> int:
        """Delete what nobody sent and what the agent looked at long ago; how many."""
        now = now if now is not None else time.time()
        deleted = 0
        with self._lock:
            for folder in self._folders():
                record = self._read(folder.name)
                looked_at = record is not None and not record.kept
                if self._used(folder) and not looked_at:
                    continue
                keep_for = LOOKED_AT_TTL_SEC if looked_at else UNSENT_TTL_SEC
                if folder.name in self._jobs or folder.stat().st_mtime > now - keep_for:
                    continue
                shutil.rmtree(folder, ignore_errors=True)
                self._held.pop(folder.name, None)
                deleted += 1
            incoming = self.root / _INCOMING
            for part in incoming.iterdir() if incoming.is_dir() else ():
                if part.stat().st_mtime < now - UNSENT_TTL_SEC:
                    part.unlink(missing_ok=True)
        return deleted


_store = AttachmentStore()


def attachment_store() -> AttachmentStore:
    """This process's store."""
    return _store


__all__ = [
    "Attachment",
    "AttachmentStore",
    "attachment_store",
    "fingerprint",
    "safe_filename",
]
