"""The saved permissions: JSON files in ``~/.yuyutsava/access/``.

::

    zones.json            more places to protect, folders opened everywhere
    rules.json            rules for every project
    projects/<id>.json    one project: its rules, folders and level
    sessions/<id>.json    one chat: the same, and what was asked and refused
    bundles.json          named groups of permissions
    log.jsonl             every decision
    seals.json            what this program last wrote, to notice other writers

**The agent cannot change them.** No tool reaches this folder (zone ``own``) and
a sandboxed command never sees it. That leaves a command the user let run outside
the sandbox, which has the user's own rights. Two things notice one:

- This process keeps what it read. A file that changes without a valid seal is
  put back from memory, and the user is told.
- At the start, a file without a valid seal is not used until the user confirms
  it, whoever wrote it. That includes the user's own edits by hand.

A program with the user's rights can also read the key the seals are made with.
Noticing it is the aim here; stopping it is the sandbox's.

**A file that cannot be used never means "allowed".** While one is broken or
unconfirmed, everything outside the scratch folder asks.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from yuyutsava.permissions.rules import BadRule, Rule
from yuyutsava.permissions.zones import (
    AddedFolder,
    BadZones,
    Zone,
    added_folders,
    real_path,
    user_zones,
)
from yuyutsava.platform import FileLock
from yuyutsava.platform.files import replace_private_text
from yuyutsava.storage.paths import state_dir

logger = logging.getLogger("yuyutsava.permissions.store")

VERSION = 1
LEVELS = ("read_only", "careful", "standard")

#: The log is cut to its newer half at this size.
_LOG_MAX_BYTES = 5 * 1024 * 1024

#: A chat remembers this many questions and refusals; more would be a loop.
_KEEP = 200


@dataclass(frozen=True)
class Access:
    """What one access file says."""

    rules: tuple[Rule, ...] = ()
    folders: tuple[AddedFolder, ...] = ()
    zones: dict[Zone, Any] = field(default_factory=dict)
    level: str = ""
    #: The project or chat it is for, in the user's terms.
    about: str = ""
    #: Tool call id → fingerprint of what the user was asked about it.
    asked: dict[str, str] = field(default_factory=dict)
    #: ``bundles.json``: name → the permissions saved under it.
    bundles: dict[str, tuple[Rule, ...]] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


def _read(raw: Any) -> Access:
    """Check a whole file before any of it counts."""
    if not isinstance(raw, dict):
        raise BadRule("the file must hold one object")
    if raw.get("version", VERSION) != VERSION:
        raise BadRule(f"version {raw.get('version')!r} is not one this program knows")
    level = raw.get("level", "")
    if level not in ("", *LEVELS):
        raise BadRule(f"level is one of {', '.join(LEVELS)}")
    asked = raw.get("asked", {})
    rules = raw.get("rules", [])
    if not isinstance(asked, dict) or not isinstance(rules, list):
        raise BadRule("asked must be an object and rules a list")
    bundles = raw.get("bundles", {})
    if not isinstance(bundles, dict) or not all(isinstance(b, list) for b in bundles.values()):
        raise BadRule("bundles must be an object of lists")
    return Access(
        rules=tuple(Rule.from_json(r) for r in rules),
        folders=added_folders(raw.get("folders", [])),
        zones=user_zones(raw.get("zones", {})),
        level=level,
        about=str(raw.get("about", "")),
        asked={str(k): str(v) for k, v in asked.items()},
        bundles={n: tuple(Rule.from_json(r) for r in b) for n, b in bundles.items()},
        raw=raw,
    )


@dataclass(frozen=True)
class Problem:
    """A file that is not being used, and why."""

    file: Path
    #: ``broken``: cannot be read. ``changed``: written by something else.
    kind: str
    why: str


@dataclass
class _Held:
    """One file as this process knows it."""

    access: Access
    text: str
    stamp: tuple[int, ...] | None
    problem: Problem | None = None


def _stamp(path: Path) -> tuple[int, ...] | None:
    """What changes when a file does. The change time and inode cannot be set back."""
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_size


def _id(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:20]


class AccessStore:
    """Every saved permission, held in memory and written through to disk."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder or state_dir() / "access"
        self._held: dict[Path, _Held] = {}
        self._lock = threading.RLock()
        #: Called with a sentence when a file was put back. The front end shows it.
        self.tell: Callable[[str], None] = lambda text: logger.warning("%s", text)

    # -- files -------------------------------------------------------------

    @property
    def zones_file(self) -> Path:
        return self.folder / "zones.json"

    @property
    def rules_file(self) -> Path:
        return self.folder / "rules.json"

    @property
    def bundles_file(self) -> Path:
        return self.folder / "bundles.json"

    @property
    def log_file(self) -> Path:
        return self.folder / "log.jsonl"

    def project_file(self, project: str) -> Path:
        return self.folder / "projects" / f"{_id(real_path(project))}.json"

    def session_file(self, session: str) -> Path:
        return self.folder / "sessions" / f"{_id(session)}.json"

    # -- seals -------------------------------------------------------------

    def _key(self) -> bytes:
        path = self.folder / ".key"
        try:
            return bytes.fromhex(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            key = secrets.token_bytes(32)
            replace_private_text(path, key.hex() + "\n")
            return key

    def _seals(self) -> dict[str, str]:
        try:
            raw = json.loads((self.folder / "seals.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def _seal(self, path: Path, text: str) -> str:
        name = path.relative_to(self.folder).as_posix()
        return hmac.new(self._key(), f"{name}\0{text}".encode(), hashlib.sha256).hexdigest()

    def _is_sealed(self, path: Path, text: str) -> bool:
        said = self._seals().get(path.relative_to(self.folder).as_posix(), "")
        return bool(said) and hmac.compare_digest(said, self._seal(path, text))

    def _write(self, path: Path, text: str | None) -> None:
        """Write *text* and its seal; ``None`` deletes the file.

        The caller holds the disk lock, as every reader does, so nobody sees one
        without the other.
        """
        name = path.relative_to(self.folder).as_posix()
        seals = self._seals()
        if text is None:
            path.unlink(missing_ok=True)
            seals.pop(name, None)
        else:
            seals[name] = self._seal(path, text)
            replace_private_text(path, text)
        replace_private_text(
            self.folder / "seals.json", json.dumps(seals, indent=2, sort_keys=True) + "\n"
        )

    def _disk_lock(self) -> FileLock:
        self.folder.mkdir(parents=True, exist_ok=True)
        return FileLock(self.folder / ".lock")

    # -- reading -----------------------------------------------------------

    def _load(self, path: Path) -> _Held:
        """Read *path* fresh. Never raises: a file that cannot be used says so."""
        stamp = _stamp(path)
        if stamp is None:
            return _Held(Access(), "", None)
        try:
            text = path.read_text(encoding="utf-8")
            access = _read(json.loads(text))
        except (OSError, ValueError, BadRule, BadZones) as exc:
            return _Held(Access(), "", stamp, Problem(path, "broken", str(exc)))
        if not self._is_sealed(path, text):
            why = "it was changed by something other than YUYUTSAVA"
            return _Held(Access(), text, stamp, Problem(path, "changed", why))
        return _Held(access, text, stamp)

    def _get(self, path: Path) -> _Held:
        """What *path* says now, noticing a change made behind this process's back."""
        with self._lock:
            held = self._held.get(path)
            if held is not None and held.stamp == _stamp(path):
                return held
            with self._disk_lock():
                fresh = self._load(path)
                if held is None or not held.text or (fresh.stamp and not fresh.problem):
                    # The first read, a file that is new, or another YUYUTSAVA (the
                    # daemon beside a terminal) wrote it. One without a seal is
                    # read as a problem and not used.
                    self._held[path] = fresh
                    return fresh
                if fresh.stamp is None and path.relative_to(self.folder).as_posix() not in (
                    self._seals()
                ):
                    self._held[path] = fresh  # another YUYUTSAVA deleted it
                    return fresh
                kept = ""
                if fresh.stamp is not None:
                    # Theirs is set aside, not lost: it may be the user's own edit.
                    aside = self.folder / "changed" / f"{path.stem}-{int(time.time())}.json"
                    aside.parent.mkdir(exist_ok=True)
                    os.replace(path, aside)
                    kept = f" The other version is in {aside}."
                self._write(path, held.text)
                held.stamp = _stamp(path)
            self.tell(
                f"Something other than YUYUTSAVA changed your saved permissions ({path.name}). "
                f"They were put back as they were.{kept}"
            )
            self.log({"decision": "put back", "file": path.name})
            return held

    def access(self, path: Path) -> Access:
        return self._get(path).access

    def problems(self, *, project: str = "", session: str = "") -> list[Problem]:
        """The files that matter here and are not being used."""
        files = [self.zones_file, self.rules_file]
        files += [self.project_file(project)] if project else []
        files += [self.session_file(session)] if session else []
        return self.problems_in(files)

    def problems_in(self, files: Iterable[Path]) -> list[Problem]:
        return [h.problem for h in map(self._get, files) if h.problem]

    # -- writing -----------------------------------------------------------

    def change(
        self, path: Path, edit: Callable[[dict[str, Any]], None], *, about: str = ""
    ) -> None:
        """Apply *edit* to the file's contents, as the only writer.

        A file that is broken or unconfirmed is left alone: writing to it would
        seal whatever it holds. The new permission then lasts for this call only.
        """
        with self._lock, self._disk_lock():
            held = self._load(path)
            if held.problem:
                logger.warning("not saved: %s is not in use (%s)", path.name, held.problem.why)
                self._held[path] = held
                return
            raw = json.loads(held.text) if held.text else {"version": VERSION}
            if about:
                raw["about"] = about
            edit(raw)
            access = _read(raw)
            text = json.dumps(raw, indent=2, ensure_ascii=False) + "\n"
            self._write(path, text)
            self._held[path] = _Held(access, text, _stamp(path))

    def add_rule(self, path: Path, rule: Rule, *, about: str = "") -> None:
        """Save *rule*, replacing one that says the same."""

        def _edit(raw: dict[str, Any]) -> None:
            new = rule.to_json()
            same = {k: v for k, v in new.items() if k not in ("id", "created")}
            kept = [
                r
                for r in raw.get("rules", [])
                if {k: v for k, v in r.items() if k not in ("id", "created")} != same
            ]
            raw["rules"] = [*kept, new]

        self.change(path, _edit, about=about)

    def remove_rule(self, rule_id: str) -> Rule | None:
        """Take one rule back, from whichever file holds it."""
        for path in self.files():
            found = next((r for r in self.access(path).rules if r.id == rule_id), None)
            if found is None:
                continue

            def _edit(raw: dict[str, Any]) -> None:
                raw["rules"] = [r for r in raw["rules"] if r["id"] != rule_id]

            self.change(path, _edit)
            return found
        return None

    def set_level(self, path: Path, level: str, *, about: str = "") -> None:
        if level not in ("", *LEVELS):
            raise BadRule(f"level is one of {', '.join(LEVELS)}")

        def _edit(raw: dict[str, Any]) -> None:
            raw.pop("level", None)
            if level:
                raw["level"] = level

        self.change(path, _edit, about=about)

    def set_folder(
        self, path: Path, folder: str, *, read: bool, change: bool, about: str = ""
    ) -> None:
        """Open *folder* to the agent; neither *read* nor *change* takes it back."""
        real = real_path(folder)

        def _edit(raw: dict[str, Any]) -> None:
            kept = [f for f in raw.get("folders", []) if real_path(f["path"]) != real]
            if read or change:
                words = {"read": "allow" if read else "ask", "change": "allow" if change else "ask"}
                kept.append({"path": real, **words})
            raw["folders"] = kept

        self.change(path, _edit, about=about)

    def bundles(self) -> dict[str, tuple[Rule, ...]]:
        """The user's named groups of permissions. They allow nothing by themselves."""
        return self.access(self.bundles_file).bundles

    def save_bundle(self, name: str, rules: Iterable[Rule]) -> None:
        """Keep *rules* under *name*; no rules takes the bundle away."""
        saved = [r.to_json() for r in rules]

        def _edit(raw: dict[str, Any]) -> None:
            kept = {n: b for n, b in raw.get("bundles", {}).items() if n != name}
            raw["bundles"] = {**kept, name: saved} if saved else kept

        self.change(self.bundles_file, _edit)

    def remember_question(self, session: str, call_id: str, fingerprint: str) -> None:
        """What *call_id* asked, so its answer cannot be used for something else."""

        def _edit(raw: dict[str, Any]) -> None:
            asked = {**raw.get("asked", {}), call_id: fingerprint}
            raw["asked"] = dict(list(asked.items())[-_KEEP:])

        self.change(self.session_file(session), _edit)

    def forget_session(self, session: str) -> None:
        """Delete a chat's file, with the chat."""
        path = self.session_file(session)
        if not path.exists():
            return
        with self._lock, self._disk_lock():
            self._write(path, None)
            self._held.pop(path, None)

    def files(self) -> list[Path]:
        """Every file that can hold rules and exists."""
        found = [self.rules_file, self.zones_file, self.bundles_file]
        for name in ("projects", "sessions"):
            found += sorted((self.folder / name).glob("*.json"))
        return [p for p in found if p.exists()]

    def confirm(self, path: Path) -> None:
        """The user says a file something else changed is right: use it from now on."""
        with self._lock, self._disk_lock():
            text = path.read_text(encoding="utf-8")
            access = _read(json.loads(text))
            self._write(path, text)
            self._held[path] = _Held(access, text, _stamp(path))

    # -- the log -----------------------------------------------------------

    def log(self, entry: dict[str, Any]) -> None:
        """Add one line. Never raises: a full disk must not decide a permission."""
        line = json.dumps({"at": round(time.time(), 3), **entry}, ensure_ascii=False, default=str)
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.log_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            if self.log_file.stat().st_size > _LOG_MAX_BYTES:
                lines = self.log_file.read_text(encoding="utf-8").splitlines(keepends=True)
                replace_private_text(self.log_file, "".join(lines[len(lines) // 2 :]))
        except OSError:
            logger.debug("permission log not written", exc_info=True)


@lru_cache(maxsize=8)
def _store_in(folder: Path) -> AccessStore:
    return AccessStore(folder)


def access_store() -> AccessStore:
    """This process's one store, for the state folder in use."""
    return _store_in(state_dir() / "access")
