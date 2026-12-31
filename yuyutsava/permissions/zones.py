"""Where a path is, and what may be done there.

The zones are data: ``zones.json`` beside this file, and the user's own
``~/.yuyutsava/access/zones.json``, which can add places and be stricter.

A path has one *place* (scratch, project, an added folder, outside, a system
folder, this program's own settings) and may also carry a mark (private, or a file
other programs run). The strictest answer of them all counts.
"""

from __future__ import annotations

import fnmatch
import json
import os
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

from yuyutsava.permissions.facts import Do, Touch
from yuyutsava.platform import host_profile
from yuyutsava.storage import paths as state


class Verdict(IntEnum):
    """From least to most strict, so the strictest is ``max``."""

    ALLOW = 0
    ASK = 1
    #: No saved permission answers it.
    ASK_EVERY_TIME = 2
    NEVER = 3


_VERDICTS = {
    "allow": Verdict.ALLOW,
    "ask": Verdict.ASK,
    "ask_every_time": Verdict.ASK_EVERY_TIME,
    "never": Verdict.NEVER,
}


class Zone(str, Enum):
    SCRATCH = "scratch"
    PROJECT = "project"
    ADDED = "added"
    OUTSIDE = "outside"
    RUNS_LATER = "runs_later"
    PRIVATE = "private"
    OWN = "own"
    SYSTEM = "system"


#: The Mac's second name for every path on the writable disk.
_MAC_DATA = "/System/Volumes/Data"

#: What an agent may work in under the state folder, by the ordinary rules: its
#: TODO workspaces, the user's attachments and what it made. The rest is settings,
#: keys and databases.
_STATE_NOT_OURS = ("blobs", "workspaces", "artifacts")


def _one_name(path: str) -> str:
    """*path* by its ordinary name, on a Mac that has two for each."""
    if host_profile().is_macos and (path + "/").startswith(_MAC_DATA + "/"):
        path = path[len(_MAC_DATA) :] or "/"
    return os.path.normpath(path)


def real_path(path: str) -> str:
    """Where *path* really leads: absolute, links followed, one name per place."""
    return _one_name(os.path.realpath(os.path.abspath(os.path.expanduser(path))))


def _key(path: str) -> str:
    """*path* as the disk compares names: without case on a Mac and Windows."""
    path = unicodedata.normalize("NFC", os.path.normpath(path))
    return path if host_profile().is_linux else path.casefold()


def is_within(path: str, folder: str) -> bool:
    """Whether *path* is *folder* or in it."""
    p, f = _key(path), _key(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


def _resolved(folders: Iterable[str]) -> tuple[str, ...]:
    return tuple(real_path(f) for f in folders)


@dataclass(frozen=True)
class AddedFolder:
    """A folder outside the project the user opened to the agent."""

    path: str
    read: Verdict = Verdict.ASK
    change: Verdict = Verdict.ASK

    def verdict(self, do: Do) -> Verdict:
        return {Do.READ: self.read, Do.CHANGE: self.change}.get(do, Verdict.ASK)


@dataclass(frozen=True)
class _ZoneRule:
    name: str
    verdicts: Mapping[Do, Verdict]
    folders: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    exceptions: tuple[str, ...] = ()

    def marks(self, real: str) -> bool:
        """Whether one of this zone's folders holds *real*, or a part of it has its name."""
        if any(is_within(real, folder) for folder in self.folders):
            return True
        return any(self.has_name(part) for part in _key(real).split(os.sep))

    def has_name(self, part: str) -> bool:
        """Whether one part of a path, as :func:`_key` writes it, is one of the names."""
        return any(fnmatch.fnmatchcase(part, n) for n in self.names) and not any(
            fnmatch.fnmatchcase(part, e) for e in self.exceptions
        )


@dataclass(frozen=True)
class Placed:
    """The answer for one touch, and the zone that gave it."""

    verdict: Verdict
    zone: Zone
    zone_name: str


class BadZones(ValueError):
    """``zones.json`` cannot be used as written."""


def _rule(name: str, raw: Mapping[str, Any]) -> _ZoneRule:
    names = [_key(n) for n in raw.get("names", ())]
    return _ZoneRule(
        name=str(raw.get("name", name)),
        verdicts={do: _VERDICTS[raw[do.value]] for do in Do},
        folders=_resolved(raw.get("folders", ())),
        names=tuple(names),
        exceptions=tuple(_key(n) for n in raw.get("except", ())),
    )


@lru_cache(maxsize=4)
def _built_in(home: str) -> dict[Zone, _ZoneRule]:  # noqa: ARG001 — the key: "~" depends on it
    raw = json.loads(Path(__file__).with_name("zones.json").read_text(encoding="utf-8"))
    return {Zone(name): _rule(name, zone) for name, zone in raw["zones"].items()}


def system_folders() -> tuple[str, ...]:
    """The folders of the operating system, by every name they have."""
    named = list(host_profile().system_critical_prefixes)
    if host_profile().is_macos:
        named += ["/System", "/bin", "/sbin", "/Library/LaunchDaemons", "/private/var/db"]
    elif host_profile().is_linux:
        named += ["/bin", "/sbin", "/lib/systemd", "/run"]
    return tuple(dict.fromkeys([*named, *_resolved(named)]))


def own_files() -> tuple[str, ...]:
    """Files of this program that a setting has moved out of the state folder."""
    return _resolved(
        str(p)
        for p in (
            state.sessions_db_path(),
            state.state_db_path(),
            state.checkpoints_db_path(),
            state.interrupts_db_path(),
            state.channels_config_path(),
            state.events_config_path(),
        )
    )


@dataclass(frozen=True)
class ZoneMap:
    """Every path's zone, seen from one project."""

    project: str
    scratch: tuple[str, ...]
    #: This program's settings inside the project: ``.yuyutsava/mcp_config.json``.
    own_in_project: tuple[str, ...] = ()
    added: tuple[AddedFolder, ...] = ()
    #: The user's own additions, checked by :func:`user_zones`.
    extra: Mapping[Zone, _ZoneRule] = field(default_factory=dict)

    @classmethod
    def for_project(
        cls,
        project: str | Path,
        scratch: Iterable[str | Path],
        *,
        own: Iterable[str | Path] = (),
        added: Iterable[AddedFolder] = (),
        extra: Mapping[Zone, _ZoneRule] | None = None,
    ) -> ZoneMap:
        return cls(
            project=real_path(str(project)),
            scratch=_resolved(map(str, scratch)),
            own_in_project=_resolved(map(str, own)),
            added=tuple(added),
            extra=extra or {},
        )

    def _is_own(self, real: str) -> bool:
        if any(is_within(real, f) for f in (*self.own_in_project, *own_files())):
            return True
        home = real_path(str(state.state_dir()))
        if not is_within(real, home):
            return False
        blobs = real_path(str(state.blobs_dir()))
        free = (blobs, *(os.path.join(home, name) for name in _STATE_NOT_OURS))
        return not any(is_within(real, f) for f in free)

    def _place(self, real: str) -> tuple[Zone, AddedFolder | None]:
        if self._is_own(real):
            return Zone.OWN, None
        if any(is_within(real, f) for f in self.scratch):
            return Zone.SCRATCH, None
        if any(is_within(real, f) for f in system_folders()):
            return Zone.SYSTEM, None
        if is_within(real, self.project):
            return Zone.PROJECT, None
        # The deepest folder that holds it: a closer one says more.
        holding = [a for a in self.added if is_within(real, a.path)]
        if holding:
            return Zone.ADDED, max(holding, key=lambda a: len(a.path))
        return Zone.OUTSIDE, None

    def _names_a_system_folder(self, path: str) -> bool:
        """``/etc`` is a link on a Mac: asked for by that name it is the system's too."""
        named = _one_name(os.path.abspath(os.path.expanduser(path)))
        return any(is_within(named, f) for f in system_folders())

    def place(self, touch: Touch) -> Placed:
        """What may be done to one path, and because of which zone."""
        rules = _built_in(os.path.expanduser("~"))
        zone, added = self._place(touch.real)
        if zone is not Zone.SCRATCH and self._names_a_system_folder(touch.path):
            zone = Zone.SYSTEM
        first = added.verdict(touch.do) if added else rules[zone].verdicts[touch.do]
        found = [Placed(first, zone, rules[zone].name)]
        if zone is not Zone.SCRATCH:
            for marked in (Zone.PRIVATE, Zone.RUNS_LATER):
                extra = self.extra.get(marked)
                if rules[marked].marks(touch.real) or (extra and extra.marks(touch.real)):
                    verdict = max(
                        rules[marked].verdicts[touch.do],
                        extra.verdicts[touch.do] if extra else Verdict.ALLOW,
                    )
                    found.append(Placed(verdict, marked, rules[marked].name))
        return max(found, key=lambda p: p.verdict)

    def search(self, root: str) -> SearchFilter:
        """What a search of *root*, already allowed, may look at."""
        return SearchFilter(self, root)

    def _rules_of(self, zone: Zone) -> tuple[_ZoneRule, ...]:
        built_in = _built_in(os.path.expanduser("~"))[zone]
        return (built_in, self.extra[zone]) if zone in self.extra else (built_in,)

    def private_rules(self) -> tuple[_ZoneRule, ...]:
        """What is private: the built-in list, then the user's."""
        return self._rules_of(Zone.PRIVATE)

    def runs_later_rules(self) -> tuple[_ZoneRule, ...]:
        """What other programs run: the built-in list, then the user's."""
        return self._rules_of(Zone.RUNS_LATER)


class SearchFilter:
    """Keeps a walk of one folder out of what the user was not asked about.

    Leaving out private files is what lets a search of the project go ahead
    without a question. A link is followed only when it stays in the folder.
    Allowed to search a private folder itself, it sees what is in it.
    """

    def __init__(self, zones: ZoneMap, root: str) -> None:
        self._zones = zones
        self._root = real_path(root)
        self._private = zones.private_rules()
        self._looking_at_private = any(rule.marks(self._root) for rule in self._private)
        # Compared by name while walking down, so only what is under the root counts.
        self._hidden = {
            _key(folder)
            for folder in (
                *(f for rule in self._private for f in rule.folders),
                *system_folders(),
                *own_files(),
                *zones.own_in_project,
                real_path(str(state.state_dir())),
            )
            if folder != self._root and is_within(folder, self._root)
        }
        #: How many files and folders were left out, for the answer to say so.
        self.left_out = 0

    def keeps(self, path: str, *, is_link: bool) -> bool:
        """Whether the walk may show *path* and go into it."""
        keep = self._keeps(path, is_link)
        self.left_out += not keep
        return keep

    def _keeps(self, path: str, is_link: bool) -> bool:
        if is_link:
            real = real_path(path)
            if not is_within(real, self._root):
                return False
            placed = self._zones.place(Touch(Do.READ, real, real))
            return self._looking_at_private or placed.verdict < Verdict.ASK_EVERY_TIME
        if self._looking_at_private:
            return True
        name = _key(os.path.basename(path))
        return not any(rule.has_name(name) for rule in self._private) and (
            not self._hidden or _key(path) not in self._hidden
        )


def added_folders(raw: Any) -> tuple[AddedFolder, ...]:
    """The ``folders`` list of an access file: ``{"path", "read", "change"}`` each."""
    if not isinstance(raw, list):
        raise BadZones("folders must be a list")
    found = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise BadZones("each folder needs a path")
        said = {k: item.get(k, "ask") for k in ("read", "change")}
        if any(v not in ("allow", "ask") for v in said.values()):
            raise BadZones(f"{item['path']}: read and change are 'allow' or 'ask'")
        found.append(
            AddedFolder(real_path(item["path"]), **{k: _VERDICTS[v] for k, v in said.items()})
        )
    return tuple(found)


def user_zones(raw: Any) -> dict[Zone, _ZoneRule]:
    """The ``zones`` part of the user's ``zones.json``: more places to protect.

    Only ``private`` and ``runs_later`` can grow. The answer stays at least as
    strict as the built-in one, whatever the file says.
    """
    if not isinstance(raw, dict):
        raise BadZones("zones must be an object")
    found: dict[Zone, _ZoneRule] = {}
    for name, zone in raw.items():
        if name not in (Zone.PRIVATE.value, Zone.RUNS_LATER.value) or not isinstance(zone, dict):
            raise BadZones(f"{name}: only 'private' and 'runs_later' can be extended")
        said = {do.value: zone.get(do.value, "ask") for do in Do}
        lists = {k: zone.get(k, []) for k in ("folders", "names")}
        if any(v not in _VERDICTS for v in said.values()) or not all(
            isinstance(v, list) and all(isinstance(x, str) for x in v) for v in lists.values()
        ):
            raise BadZones(f"{name}: folders and names are lists of text")
        found[Zone(name)] = _rule(name, {**said, **lists})
    return found
