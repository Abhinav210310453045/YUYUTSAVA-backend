"""One saved permission, and what it covers.

A rule says exactly what it allows: these files, this command, these tools. The
question that made it showed the same words, so nobody has agreed to more than
they read. A rule that would need to say "every command" cannot be written.
"""

from __future__ import annotations

import os
import re
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from typing import Any

from yuyutsava.permissions.facts import (
    Connect,
    Do,
    Fact,
    McpCall,
    ProjectSkill,
    Run,
    Touch,
    UseTool,
)
from yuyutsava.permissions.zones import is_within

ALLOW, ASK, DENY = "allow", "ask", "deny"

#: What makes a command more than one plain program with arguments.
_SHELL = re.compile(r"[;&|<>$`(){}\n\r\\*?\[\]!#~'\"]")

#: Programs that run whatever they are given, or remove things for a living. A
#: pattern on one of these would mean "anything".
_ONLY_EXACT = frozenset(
    "sudo doas su pkexec env xargs nohup time timeout nice watch command eval exec source "
    "sh bash zsh fish dash ksh pwsh powershell cmd python python3 node deno bun ruby perl php "
    "lua osascript awk sed find ssh scp rsync docker podman kubectl rm rmdir mv dd chmod chown "
    "curl wget nc npx uvx bunx pnpx tee crontab launchctl systemctl".split()
)


#: Quoted text that the shell leaves alone: a commit message, a name with a space.
_QUOTED = re.compile(r"'[^'\n\r]*'|\"[^\"$`\\!\n\r]*\"")


def _bare(command: str) -> str:
    """*command* with harmless quoted text replaced, at the same length."""
    return _QUOTED.sub(lambda found: "q" * len(found.group()), command)


def pattern_for(command: str) -> str | None:
    """``npm install left-pad`` → ``npm install *``; ``None`` when only the exact text will do.

    Never for commands joined together: those are remembered word for word.
    """
    bare = _bare(command)
    words = bare.split()
    if _SHELL.search(bare) or len(words) < 2:
        return None
    program = words[0].rsplit("/", 1)[-1].removesuffix(".exe").lower()
    if "=" in words[0] or program in _ONLY_EXACT or re.match(r"python\d", program):
        return None
    start = f"{words[0]} {words[1]}"
    # Written plainly: a quoted program or a second space would not match later.
    if not re.fullmatch(r"[a-z][a-z0-9:_-]*", words[1]) or not command.startswith(start):
        return None
    return f"{start} *"


def command_matches(rule: str, command: str) -> bool:
    """Whether *rule*, an exact command or one from :func:`pattern_for`, is *command*."""
    if rule == command:
        return True
    start = rule.removesuffix(" *")
    if start == rule or pattern_for(f"{start} x") != rule or _SHELL.search(_bare(command)):
        return False
    return command == start or command.startswith(start + " ")


def host_matches(rule: str, host: str) -> bool:
    """``*.example.com`` is every name under it and not ``example.com`` itself."""
    rule, host = rule.lower().rstrip("."), host.lower().rstrip(".")
    return host.endswith(rule[1:]) if rule.startswith("*.") else rule == host


class BadRule(ValueError):
    """A rule in an access file cannot be used as written."""


@dataclass(frozen=True)
class Rule:
    """One saved permission. ``do`` decides which of the other fields count."""

    decision: str
    #: ``read`` ``change`` ``delete`` ``run`` ``connect`` ``mcp`` ``tool`` ``skill``
    do: str
    id: str = field(default_factory=lambda: f"r_{uuid.uuid4().hex[:10]}")
    # read, change, delete
    path: str = ""
    whole_folder: bool = False
    # run
    where: str = ""  # "sandbox" or "outside"
    command: str = ""
    #: The ``*`` in the command is the command's own: nothing but this text.
    exact: bool = False
    folder: str = ""
    may_delete_in: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    # skill: of the text that was allowed
    digest: str = ""
    # mcp, tool and skill
    server: str = ""
    tools: tuple[str, ...] = ()
    #: Which agents it is for: names, or ``*`` for all.
    agents: tuple[str, ...] = ("*",)
    #: The words the question used for it.
    says: str = ""
    created: float = field(default_factory=time.time)
    expires: float | None = None

    @classmethod
    def from_json(cls, raw: Any) -> Rule:
        """Read one rule, refusing anything unknown rather than guessing."""
        if not isinstance(raw, Mapping):
            raise BadRule("a rule must be an object")
        known = {f.name: f for f in fields(cls)}
        if unknown := set(raw) - set(known):
            raise BadRule(f"unknown field {sorted(unknown)[0]!r}")
        values = dict(raw)
        for name in ("may_delete_in", "hosts", "tools", "agents"):
            if name in values:
                if not isinstance(values[name], list) or not all(
                    isinstance(v, str) for v in values[name]
                ):
                    raise BadRule(f"{name} must be a list of text")
                values[name] = tuple(values[name])
        if values.get("decision") not in (ALLOW, ASK, DENY):
            raise BadRule("decision is 'allow', 'ask' or 'deny'")
        if values.get("do") not in _NEEDS:
            raise BadRule(f"do is one of {', '.join(_NEEDS)}")
        for name in ("path", "where", "command", "folder", "server", "digest", "says", "id"):
            if not isinstance(values.get(name, ""), str):
                raise BadRule(f"{name} must be text")
        rule = cls(**values)
        if missing := [n for n in _NEEDS[rule.do] if not getattr(rule, n)]:
            raise BadRule(f"a {rule.do!r} rule needs {missing[0]!r}")
        return rule

    def to_json(self) -> dict[str, Any]:
        """Only what says something, so the file stays readable."""
        found: dict[str, Any] = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if value in ("", (), False, None) or (f.name == "agents" and value == ("*",)):
                continue
            found[f.name] = list(value) if isinstance(value, tuple) else value
        return found

    def covers(self, fact: Fact, agent: str) -> bool:
        """Whether this rule is about *fact*, done by *agent*, now."""
        if self.expires is not None and time.time() >= self.expires:
            return False
        if "*" not in self.agents and agent not in self.agents:
            return False
        match fact:
            case Touch():
                return self._covers_touch(fact)
            case Run():
                return self._covers_run(fact)
            case Connect():
                return self.do == "connect" and any(host_matches(h, fact.host) for h in self.hosts)
            case McpCall():
                return self.do == "mcp" and self.server == fact.server and fact.tool in self.tools
            case UseTool():
                return self.do == "tool" and fact.tool in self.tools
            case ProjectSkill():
                named = self.do == "skill" and fact.name in self.tools
                return named and (self.decision == DENY or fact.digest == self.digest)

    def _covers_touch(self, touch: Touch) -> bool:
        if self.do != touch.do.value:
            return False
        inside = is_within(touch.real, self.path)
        if self.decision == DENY:
            # Deleting a folder deletes what a rule protects in it.
            return inside or (touch.do is Do.DELETE and is_within(self.path, touch.real))
        if self.whole_folder:
            return inside
        return inside and is_within(self.path, touch.real) and not touch.whole_folder

    def _covers_run(self, run: Run) -> bool:
        if self.do != "run":
            return False
        if self.command != run.command and (
            self.exact or not command_matches(self.command, run.command)
        ):
            return False
        if self.decision == DENY:
            return True
        if self.where != ("sandbox" if run.sandboxed else "outside"):
            return False
        if self.folder != run.folder:
            return False
        return all(any(is_within(d, a) for a in self.may_delete_in) for d in run.delete_in) and all(
            any(host_matches(a, h) for a in self.hosts) for h in run.hosts
        )


def moved(rule: Rule, old: str, new: str) -> Rule:
    """*rule* for another project: its places in *old* are the same places in *new*."""

    def _move(path: str) -> str:
        return new + path[len(old) :] if path == old or path.startswith(old + os.sep) else path

    return replace(
        rule,
        path=_move(rule.path),
        folder=_move(rule.folder),
        may_delete_in=tuple(map(_move, rule.may_delete_in)),
    )


#: The fields a rule of each kind cannot do without.
_NEEDS: dict[str, tuple[str, ...]] = {
    "read": ("path",),
    "change": ("path",),
    "delete": ("path",),
    "run": ("command", "where"),
    "connect": ("hosts",),
    "mcp": ("server", "tools"),
    "tool": ("tools",),
    "skill": ("tools", "digest"),
}
