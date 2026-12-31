"""What a tool call will do, in plain facts.

A describer (:mod:`yuyutsava.permissions.describe`) turns a tool's name and
arguments into an :class:`Action`: the files it touches, the command it runs, the
website it connects to. The gateway decides about these facts and never about the
tool's own word for them, which is what let a search claim it was in the scratch
folder while it read a key.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from enum import Enum


class Do(str, Enum):
    """What happens to a file."""

    READ = "read"
    CHANGE = "change"  # create, write or replace
    DELETE = "delete"


@dataclass(frozen=True)
class Touch:
    """One file or folder.

    ``path`` is what was asked for; ``real`` is where that leads once links are
    followed, and is what gets decided about and used.
    """

    do: Do
    path: str
    real: str
    #: Everything in the folder too: a search, a listing with ``**``, a delete.
    whole_folder: bool = False


@dataclass(frozen=True)
class Run:
    """One command or script."""

    command: str
    #: In the sandbox, or with all of the user's rights.
    sandboxed: bool
    admin: bool = False
    #: Where it starts, if not in the scratch folder.
    folder: str = ""
    #: Sandbox only: where it may delete or rename besides the scratch folder.
    delete_in: tuple[str, ...] = ()
    #: Sandbox only: the websites it may reach.
    hosts: tuple[str, ...] = ()
    #: It goes on in the background, until it ends or somebody stops it.
    stays: bool = False
    #: Not a command of its own, but text typed into this one, which already runs.
    typed_into: str = ""


@dataclass(frozen=True)
class Connect:
    """One web address this program itself opens."""

    url: str
    host: str


@dataclass(frozen=True)
class McpCall:
    """One tool of an MCP server. The two flags are the server's own claims."""

    server: str
    tool: str
    says_read_only: bool = False
    says_deletes: bool = False


@dataclass(frozen=True)
class UseTool:
    """A tool nobody described, so all that is known is its name."""

    tool: str


@dataclass(frozen=True)
class ProjectSkill:
    """Instructions that came with the project, which the agent wants to follow."""

    name: str
    #: Of its text, so a changed one asks again.
    digest: str


Fact = Touch | Run | Connect | McpCall | UseTool | ProjectSkill


@dataclass(frozen=True)
class McpToolInfo:
    """One tool of an MCP server, with what the server says about it."""

    name: str
    says_read_only: bool = False
    says_deletes: bool = False


@dataclass(frozen=True)
class Shown:
    """One line, or one block, of a question."""

    label: str
    text: str
    #: Show it as it is, over several lines: a command, a file's text.
    block: bool = False


@dataclass(frozen=True)
class Action:
    """One tool call: the facts to decide about, and what a person should see."""

    tool: str
    facts: tuple[Fact, ...] = ()
    #: The agent's own words for why. Never proof of anything.
    reason: str = ""
    #: More for the question: the text of a file, the arguments of an MCP tool.
    shown: tuple[Shown, ...] = field(default=())
    #: Several permissions asked for ahead of time (``tr_request_access``). Nothing
    #: happens now, so the only answers are the ones that are remembered.
    ahead: bool = False

    def fingerprint(self) -> str:
        """The same for the same facts. An answer counts only for what was asked."""
        facts = [[type(f).__name__, asdict(f)] for f in self.facts]
        shown = [asdict(s) for s in self.shown]
        text = json.dumps([self.tool, facts, shown], sort_keys=True, default=str)
        return hashlib.sha256(text.encode()).hexdigest()
