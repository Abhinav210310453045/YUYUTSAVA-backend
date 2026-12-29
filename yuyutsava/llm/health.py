"""Which models answered lately, and which didn't: a small file every process shares.

What a suggestion rests on. "Worked 4 minutes ago" is a promise a model list can't
make: a provider lists models it will refuse to run. So each answer and each failure
is written down against the model and where it runs (``ModelTarget.served_as``) and kept
for a day, after which it says nothing about now.

A record is a hint. Losing one, to a crash or to two processes writing at once,
costs a less exact suggestion and nothing else, so nothing here raises or waits.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from yuyutsava.llm.trouble import Trouble
from yuyutsava.platform.files import replace_text
from yuyutsava.storage.paths import state_dir

logger = logging.getLogger("yuyutsava.llm.health")

#: How long a record is worth anything.
_KEPT_SEC = 24 * 3600.0
#: A model in steady use is written down this often, not on every call.
_AGAIN_SEC = 60.0


@dataclass(frozen=True)
class Health:
    """What is known of one model. Times are epoch seconds; ``0`` is never."""

    worked: float = 0.0
    failed: float = 0.0
    #: The last failure's :class:`~yuyutsava.llm.trouble.Kind`, and whether it clears by waiting.
    kind: str = ""
    clears: bool = False

    @property
    def ok(self) -> bool:
        """It answered, and nothing has gone wrong since."""
        return self.worked > self.failed

    @property
    def refused(self) -> bool:
        """The last thing it did was say no, for a reason waiting won't change."""
        return self.failed > self.worked and not self.clears

    def in_words(self) -> str:
        """The last thing it did, and when; ``""`` when nothing is known."""
        if self.ok:
            return f"worked {_ago(self.worked)}"
        if not self.failed:
            return ""
        if self.refused:
            return f"can't be used, tried {_ago(self.failed)}"
        return f"didn't answer {_ago(self.failed)}"


def _ago(when: float) -> str:
    minutes = round((time.time() - when) / 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = round(minutes / 60)
    return f"{hours} hour{'s' if hours != 1 else ''} ago"


class ModelHealth:
    """The record, in the file at *path*; without one, this object's own."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._known: dict[str, Health] = {}
        self._read_at = 0.0

    def of(self, reference: str) -> Health:
        """What is known of *reference*; an empty record when nothing is."""
        return self.all().get(reference, Health())

    def all(self) -> dict[str, Health]:
        """Every model with a record from the last day."""
        with self._lock:
            self._refresh()
            oldest = time.time() - _KEPT_SEC
            return {k: h for k, h in self._known.items() if max(h.worked, h.failed) > oldest}

    async def worked(self, reference: str) -> None:
        """*reference* answered."""
        now, known = time.time(), self._known.get(reference, Health())
        if not known.ok or now - known.worked >= _AGAIN_SEC:
            await self._note(reference, worked=now)

    async def failed(self, reference: str, trouble: Trouble) -> None:
        """*reference* didn't answer."""
        kind = trouble.kind.value
        await self._note(reference, failed=time.time(), kind=kind, clears=trouble.clears)

    async def _note(self, reference: str, **changes: object) -> None:
        if self._path is None:
            self._write(reference, **changes)
        else:
            await asyncio.to_thread(self._write, reference, **changes)

    def _write(self, reference: str, **changes: object) -> None:
        with self._lock:
            self._refresh()
            record = {**asdict(self._known.get(reference, Health())), **changes}
            self._known[reference] = Health(**record)
            oldest = time.time() - _KEPT_SEC
            self._known = {k: h for k, h in self._known.items() if max(h.worked, h.failed) > oldest}
            if self._path is None:
                return
            try:
                body = json.dumps({k: asdict(h) for k, h in self._known.items()}, indent=1)
                replace_text(self._path, body)
                self._read_at = self._path.stat().st_mtime
            except OSError:
                logger.debug("could not write %s", self._path, exc_info=True)

    def _refresh(self) -> None:
        """Take in what another process wrote since."""
        if self._path is None:
            return
        try:
            changed = self._path.stat().st_mtime
            if changed == self._read_at:
                return
            found = json.loads(self._path.read_text(encoding="utf-8"))
            self._known = {name: Health(**record) for name, record in found.items()}
            self._read_at = changed
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, AttributeError):
            logger.debug("could not read %s", self._path, exc_info=True)


@lru_cache(maxsize=1)
def model_health() -> ModelHealth:
    """The record every process shares, in ``model_health.json`` in the state folder."""
    return ModelHealth(state_dir() / "model_health.json")


__all__ = ["Health", "ModelHealth", "model_health"]
