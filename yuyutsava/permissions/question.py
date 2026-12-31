"""The question a person sees, and the answers it takes.

Everything about to happen is in it: the whole command, the address, where a
download goes, the text of a file. The agent's reason is labelled as its own
words, because it can say anything.

**An answer never covers more than its button said.** Each choice carries the
rules it would save together with the words for them, so what is saved and what
is read cannot drift apart. When no words could say it, only "once" is offered.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from yuyutsava.models.interrupts import PermissionChoice, PermissionInterrupt, PermissionLine
from yuyutsava.permissions.describe import short_path
from yuyutsava.permissions.facts import Action, Connect, Do, Fact, McpCall, Run, Touch, UseTool
from yuyutsava.permissions.rules import ALLOW, Rule, pattern_for
from yuyutsava.permissions.zones import Verdict, real_path
from yuyutsava.text import visible

#: The answers every surface can send. Anything else is a no.
ONCE, SESSION, PROJECT, REFUSE = "approve", "session", "project", "reject"


@dataclass(frozen=True)
class Finding:
    """One fact and what the gateway thinks of it."""

    fact: Fact
    verdict: Verdict
    #: Where it is, in words: "outside the project".
    where: str = ""
    why: str = ""


@dataclass(frozen=True)
class McpToolInfo:
    """One tool of a server, for the choice of several at once."""

    name: str
    says_read_only: bool = False
    says_deletes: bool = False


@dataclass(frozen=True)
class Answer:
    """What the person said."""

    allowed: bool
    #: ``""`` once, else ``session`` or ``project``.
    keep: str = ""
    #: MCP: which tools, by name. Empty is the one that was asked about.
    tools: tuple[str, ...] = ()
    note: str = ""


def parse_answer(raw: Any) -> Answer:
    """Read a reply. Only the exact words allow; anything unclear is a no.

    A plain word, or JSON from a surface that offered more: ``{"answer":
    "session", "tools": ["get_issue"], "note": ""}``.
    """
    text = str(raw or "").strip()
    tools: tuple[str, ...] = ()
    note = ""
    if text.startswith("{"):
        try:
            said = json.loads(text)
        except ValueError:
            return Answer(False)
        if not isinstance(said, dict):
            return Answer(False)
        listed = said.get("tools") or []
        if not isinstance(listed, list) or not all(isinstance(t, str) for t in listed):
            return Answer(False)
        text, tools, note = str(said.get("answer", "")), tuple(listed), str(said.get("note", ""))
    word = text.lower().removeprefix("approve_")
    if word in (SESSION, PROJECT):
        return Answer(True, word, tools, note)
    if word in (ONCE, "once", "yes", "y", "allow", "ok", "a"):
        return Answer(True, "", tools, note)
    return Answer(False, note=note)


def _one_line(text: str) -> str:
    """*text* with nothing hidden and no line of its own making.

    Here and not in each surface, so none can forget: a control code or a line
    break from the agent could otherwise make a question say something else.
    """
    return " ".join(visible(text).split())


# -- words -----------------------------------------------------------------


def _title(findings: Sequence[Finding]) -> str:
    first = findings[0].fact
    match first:
        case Run(admin=True):
            return "Run a command as administrator"
        case Run(sandboxed=False):
            return "Run a command on your computer"
        case Run(delete_in=(_, *_)):
            return "Let a command delete files"
        case Run(hosts=(_, *_)):
            return "Let a command use the internet"
        case Run():
            return "Run a command"
        case Connect():
            return "Download a file"
        case McpCall():
            return f"Use {first.server}"
        case UseTool():
            return "Use a tool"
        case Touch(do=Do.READ):
            return "Read a folder" if first.whole_folder else "Read a file"
        case Touch(do=Do.CHANGE):
            return "Write a file"
        case Touch():
            return "Delete a folder" if first.whole_folder else "Delete a file"


def _lines(finding: Finding) -> list[PermissionLine]:
    line = PermissionLine
    fact = finding.fact
    match fact:
        case Run():
            found = [line(label="Command", text=fact.command, block=True)]
            if fact.admin:
                found.append(line(label="Runs as", text="administrator, with every right"))
            elif not fact.sandboxed:
                found.append(line(label="Runs with", text="all of your rights, not in the sandbox"))
            if fact.delete_in:
                places = ", ".join(map(short_path, fact.delete_in))
                found.append(line(label="May delete in", text=places))
            if fact.hosts:
                found.append(line(label="May connect to", text=", ".join(fact.hosts)))
        case Connect():
            found = [line(label="From", text=fact.url)]
        case McpCall():
            found = [line(label="Tool", text=fact.tool)]
            if fact.says_deletes:
                found.append(line(label="It says", text="it can delete or change things for good"))
        case UseTool():
            found = [line(label="Tool", text=fact.tool)]
        case Touch():
            label = {Do.READ: "Read", Do.CHANGE: "Write to", Do.DELETE: "Delete"}[fact.do]
            found = [line(label=label, text=short_path(fact.path))]
            if real_path(os.path.dirname(fact.path)) != os.path.dirname(fact.real) or (
                os.path.basename(fact.path) != os.path.basename(fact.real)
            ):
                found.append(line(label="Which is really", text=short_path(fact.real)))
    if finding.where:
        found.append(line(label="Where", text=finding.where))
    if finding.why:
        found.append(line(label="Note", text=finding.why))
    return found


# -- choices ---------------------------------------------------------------


def _too_wide(folder: str) -> bool:
    """A folder nobody means by "this folder": the disk, or a whole home."""
    home = real_path("~")
    return folder.count(os.sep) < 2 or home == folder or home.startswith(folder + os.sep)


def rule_for(fact: Fact) -> Rule | None:
    """The rule that remembers *fact*, with its own words; ``None`` if none could be fair."""
    match fact:
        case Touch(do=Do.READ):
            folder = fact.real if fact.whole_folder else os.path.dirname(fact.real)
            if _too_wide(folder):
                if fact.whole_folder:
                    return None
                return Rule(ALLOW, "read", path=fact.real, says=f"read {short_path(fact.real)}")
            says = f"read files in {short_path(folder)}"
            return Rule(ALLOW, "read", path=folder, whole_folder=True, says=says)
        case Touch(do=Do.CHANGE):
            return Rule(ALLOW, "change", path=fact.real, says=f"write {short_path(fact.real)}")
        case Touch():
            says = f"delete {short_path(fact.real)}"
            return Rule(ALLOW, "delete", path=fact.real, whole_folder=fact.whole_folder, says=says)
        case Run(admin=True):
            return None
        case Run():
            # A pattern only where the sandbox limits what it could mean.
            command = (pattern_for(fact.command) if fact.sandboxed else None) or fact.command
            says = f"run “{command}”"
            if fact.sandboxed:
                says += " in the sandbox"
            if fact.delete_in:
                says += f", deleting in {', '.join(map(short_path, fact.delete_in))}"
            if fact.hosts:
                says += f", connecting to {', '.join(fact.hosts)}"
            return Rule(
                ALLOW,
                "run",
                where="sandbox" if fact.sandboxed else "outside",
                command=command,
                may_delete_in=fact.delete_in,
                hosts=fact.hosts,
                says=says,
            )
        case Connect():
            if not fact.host:
                return None
            return Rule(ALLOW, "connect", hosts=(fact.host,), says=f"download from {fact.host}")
        case McpCall():
            return mcp_rule(fact.server, (fact.tool,))
        case UseTool():
            return Rule(ALLOW, "tool", tools=(fact.tool,), says=f"use {fact.tool}")


def mcp_rule(server: str, tools: Iterable[str]) -> Rule:
    named = tuple(sorted(set(tools)))
    listed = ", ".join(named) if len(named) <= 6 else f"{len(named)} tools"
    return Rule(ALLOW, "mcp", server=server, tools=named, says=f"use {listed} of {server}")


@dataclass(frozen=True)
class Question:
    """A question ready to ask, with what each answer would save."""

    prompt: dict[str, Any]
    rules: tuple[Rule, ...] = field(default=())
    server_tools: tuple[McpToolInfo, ...] = ()

    def saved_by(self, answer: Answer) -> tuple[Rule, ...]:
        """The rules *answer* saves. Only what the question offered can be in them."""
        if not answer.keep or not self.rules:
            return ()
        if not answer.tools:
            return self.rules
        offered = {t.name for t in self.server_tools}
        picked = [t for t in answer.tools if t in offered]
        return tuple(
            replace(mcp_rule(r.server, {*picked, *r.tools}), agents=r.agents) for r in self.rules
        )


def build(
    action: Action,
    findings: Sequence[Finding],
    *,
    agent: str,
    session_id: str | None,
    agent_path: str | None,
    server_tools: Sequence[McpToolInfo] = (),
    notes: Sequence[str] = (),
) -> Question:
    """The question for everything in *findings* that needs an answer."""
    lines = [line for f in findings for line in _lines(f)]
    lines += [PermissionLine(label=s.label, text=s.text, block=s.block) for s in action.shown]
    lines += [PermissionLine(label="Note", text=n) for n in notes]
    lines = [
        line.model_copy(update={"text": visible(line.text) if line.block else _one_line(line.text)})
        for line in lines
    ]

    rules: tuple[Rule, ...] = ()
    if all(f.verdict < Verdict.ASK_EVERY_TIME for f in findings):
        made = [rule_for(f.fact) for f in findings]
        if all(made):
            rules = tuple(r for r in made if r)

    choices = [PermissionChoice(answer=ONCE, label="Allow once")]
    if rules:
        says = _one_line(" and ".join(r.says for r in rules))
        choices += [
            PermissionChoice(answer=SESSION, label="Allow in this chat", covers=says),
            PermissionChoice(answer=PROJECT, label="Always in this project", covers=says),
        ]
    choices.append(PermissionChoice(answer=REFUSE, label="Don't allow"))

    prompt = PermissionInterrupt(
        title=_title(findings),
        agent=agent,
        lines=lines,
        reason=_one_line(action.reason),
        choices=choices,
        tool=action.tool,
        serious=any(
            f.verdict >= Verdict.ASK_EVERY_TIME
            or (isinstance(f.fact, Run) and not f.fact.sandboxed)
            for f in findings
        ),
        server_tools=[
            {"name": t.name, "read_only": t.says_read_only, "deletes": t.says_deletes}
            for t in server_tools
        ]
        if rules
        else [],
        session_id=session_id,
        agent_path=agent_path,
    )
    return Question(prompt.to_interrupt_dict(), rules, tuple(server_tools))
