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
from yuyutsava.permissions.describe import place_words
from yuyutsava.permissions.facts import (
    Action,
    Connect,
    Do,
    Fact,
    McpCall,
    McpToolInfo,
    ProjectSkill,
    Run,
    Touch,
    UseTool,
)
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
class Answer:
    """What the person said."""

    allowed: bool
    #: ``""`` once, else ``session`` or ``project``.
    keep: str = ""
    #: Which of several things on offer: names of an MCP server's tools, ``read`` or
    #: ``all`` for a group of them, or the numbers of what was asked for ahead.
    #: Empty is what the question was about.
    pick: tuple[str, ...] = ()
    note: str = ""


def parse_answer(raw: Any) -> Answer:
    """Read a reply. Only the exact words allow; anything unclear is a no.

    A plain word, or JSON from a surface that offered more: ``{"answer":
    "session", "pick": ["get_issue"], "note": ""}``.
    """
    text = str(raw or "").strip()
    pick: tuple[str, ...] = ()
    note = ""
    if text.startswith("{"):
        try:
            said = json.loads(text)
        except ValueError:
            return Answer(False)
        if not isinstance(said, dict):
            return Answer(False)
        listed = said.get("pick") or []
        if not isinstance(listed, list) or not all(isinstance(t, str) for t in listed):
            return Answer(False)
        text, pick, note = str(said.get("answer", "")), tuple(listed), str(said.get("note", ""))
    word = text.lower().removeprefix("approve_")
    if word in (SESSION, PROJECT):
        return Answer(True, word, pick, note)
    if word in (ONCE, "once", "yes", "y", "allow", "ok", "a"):
        return Answer(True, "", pick, note)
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
        case Run(typed_into=into) if into:
            return "Type into a command on your computer"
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
        case ProjectSkill():
            return "Follow instructions that came with this project"
        case Touch(do=Do.READ):
            return "Read a folder" if first.whole_folder else "Read a file"
        case Touch(do=Do.CHANGE):
            return "Write a file"
        case Touch():
            return "Delete a folder" if first.whole_folder else "Delete a file"


def _run_lines(fact: Run, project: str) -> list[PermissionLine]:
    line = PermissionLine
    if fact.typed_into:
        return [
            line(label="Text", text=fact.command, block=True),
            line(label="Into", text=fact.typed_into, block=True),
            line(label="Runs with", text="all of your rights, not in the sandbox"),
        ]
    found = [line(label="Command", text=fact.command, block=True)]
    if fact.admin:
        found.append(line(label="Runs as", text="administrator, with every right"))
    elif not fact.sandboxed:
        found.append(line(label="Runs with", text="all of your rights, not in the sandbox"))
    if fact.folder:
        found.append(line(label="In", text=place_words(fact.folder, project)))
    if fact.delete_in:
        places = ", ".join(place_words(p, project) for p in fact.delete_in)
        found.append(line(label="May delete in", text=places))
    if fact.hosts:
        found.append(line(label="May connect to", text=", ".join(fact.hosts)))
    if fact.stays:
        found.append(
            line(label="Keeps running", text="in the background, until it ends or you stop it")
        )
    return found


def _lines(finding: Finding, project: str) -> list[PermissionLine]:
    line = PermissionLine
    fact = finding.fact
    match fact:
        case Run():
            found = _run_lines(fact, project)
        case Connect():
            found = [line(label="From", text=fact.url)]
        case McpCall():
            found = [line(label="Tool", text=fact.tool)]
            if fact.says_deletes or fact.says_read_only:
                says = "can delete or change things for good" if fact.says_deletes else "only reads"
                found.append(line(label=f"{fact.server} says", text=f"this {says}"))
        case UseTool():
            found = [line(label="Tool", text=fact.tool)]
        case ProjectSkill():
            found = [line(label="Skill", text=fact.name)]
        case Touch():
            label = {Do.READ: "Read", Do.CHANGE: "Write to", Do.DELETE: "Delete"}[fact.do]
            found = [line(label=label, text=place_words(fact.path, project))]
            if real_path(os.path.dirname(fact.path)) != os.path.dirname(fact.real) or (
                os.path.basename(fact.path) != os.path.basename(fact.real)
            ):
                found.append(line(label="Which is really", text=place_words(fact.real, project)))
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


def _touch_rule(fact: Touch, project: str) -> Rule | None:
    match fact:
        case Touch(do=Do.READ):
            folder = fact.real if fact.whole_folder else os.path.dirname(fact.real)
            if _too_wide(folder):
                if fact.whole_folder:
                    return None
                return Rule(
                    ALLOW, "read", path=fact.real, says=f"read {place_words(fact.real, project)}"
                )
            says = f"read files in {place_words(folder, project)}"
            return Rule(ALLOW, "read", path=folder, whole_folder=True, says=says)
        case Touch(whole_folder=True) if _too_wide(fact.real):
            return None
        case Touch(do=Do.CHANGE):
            what = "files in " if fact.whole_folder else ""
            says = f"write {what}{place_words(fact.real, project)}"
            return Rule(ALLOW, "change", path=fact.real, whole_folder=fact.whole_folder, says=says)
        case Touch():
            what = " and everything in it" if fact.whole_folder else ""
            says = f"delete {place_words(fact.real, project)}{what}"
            return Rule(ALLOW, "delete", path=fact.real, whole_folder=fact.whole_folder, says=says)


def _run_rule(fact: Run, project: str) -> Rule | None:
    if fact.admin or fact.typed_into:
        return None
    # A pattern only where the sandbox limits what it could mean.
    pattern = pattern_for(fact.command) if fact.sandboxed else None
    command = pattern or fact.command
    says = f"run “{command}”"
    if fact.folder:
        says += f" in {place_words(fact.folder, project)}"
    if fact.sandboxed:
        says += ", in the sandbox" if fact.folder else " in the sandbox"
    if fact.delete_in:
        says += f", deleting in {', '.join(place_words(p, project) for p in fact.delete_in)}"
    if fact.hosts:
        says += f", connecting to {', '.join(fact.hosts)}"
    return Rule(
        ALLOW,
        "run",
        where="sandbox" if fact.sandboxed else "outside",
        command=command,
        exact=pattern is None and "*" in command,
        folder=fact.folder,
        may_delete_in=fact.delete_in,
        hosts=fact.hosts,
        says=says,
    )


def rule_for(fact: Fact, project: str = "") -> Rule | None:
    """The rule that remembers *fact*, with its own words; ``None`` if none could be fair."""
    match fact:
        case Touch():
            return _touch_rule(fact, project)
        case Run():
            return _run_rule(fact, project)
        case Connect():
            if not fact.host:
                return None
            return Rule(ALLOW, "connect", hosts=(fact.host,), says=f"download from {fact.host}")
        case McpCall():
            return mcp_rule(fact.server, (fact.tool,))
        case UseTool():
            return Rule(ALLOW, "tool", tools=(fact.tool,), says=f"use {fact.tool}")
        case ProjectSkill():
            says = f"follow the project's skill “{fact.name}” as it is now"
            return Rule(ALLOW, "skill", tools=(fact.name,), digest=fact.digest, says=says)


def mcp_rule(server: str, tools: Iterable[str]) -> Rule:
    named = tuple(sorted(set(tools)))
    listed = ", ".join(named) if len(named) <= 6 else f"{len(named)} tools"
    return Rule(ALLOW, "mcp", server=server, tools=named, says=f"use {listed} of {server}")


def reading(tools: Iterable[McpToolInfo]) -> list[str]:
    """The tools a server says only read."""
    return [t.name for t in tools if t.says_read_only and not t.says_deletes]


def not_deleting(tools: Iterable[McpToolInfo]) -> list[str]:
    """All but the ones a server says can delete: those are picked one by one."""
    return [t.name for t in tools if not t.says_deletes]


def _picked_tools(pick: Sequence[str], tools: Sequence[McpToolInfo]) -> set[str]:
    offered = {t.name for t in tools}
    found: set[str] = set()
    for word in pick:
        # A tool that is itself called "read" is meant before the group: less is safer.
        if word in offered:
            found.add(word)
        elif word == "read":
            found.update(reading(tools))
        elif word == "all":
            found.update(not_deleting(tools))
    return found


def _warning(fact: Fact) -> str:
    """Why this one, asked for ahead, is not ticked by itself."""
    if isinstance(fact, McpCall) and fact.says_deletes:
        return f"{fact.server} says it can delete or change things for good"
    if isinstance(fact, Touch) and fact.do is Do.DELETE:
        return "deletes"
    return ""


@dataclass(frozen=True)
class Question:
    """A question ready to ask, with what each answer would save."""

    prompt: dict[str, Any]
    rules: tuple[Rule, ...] = field(default=())
    server_tools: tuple[McpToolInfo, ...] = ()
    #: Asked for ahead: one rule per item, in the order shown.
    ahead: bool = False

    def saved_by(self, answer: Answer) -> tuple[Rule, ...]:
        """The rules *answer* saves. Only what the question offered can be in them."""
        if not answer.keep or not self.rules:
            return ()
        if self.ahead:
            items = self.prompt["items"]
            picked = answer.pick or [i["id"] for i in items if not i["warning"]]
            return tuple(r for r, i in zip(self.rules, items, strict=True) if i["id"] in picked)
        if not answer.pick:
            return self.rules
        more = _picked_tools(answer.pick, self.server_tools)
        return tuple(
            replace(mcp_rule(r.server, {*more, *r.tools}), agents=r.agents) if r.do == "mcp" else r
            for r in self.rules
        )


def _shown_as_text(lines: Iterable[PermissionLine]) -> list[PermissionLine]:
    return [
        line.model_copy(update={"text": visible(line.text) if line.block else _one_line(line.text)})
        for line in lines
    ]


@dataclass(frozen=True)
class Asker:
    """Who asks, and from where."""

    agent: str
    session_id: str | None
    agent_path: str | None
    #: The project's real folder, which the words call "this project".
    project: str = ""


def build_ahead(
    action: Action,
    findings: Sequence[Finding],
    *,
    asker: Asker,
    notes: Sequence[str] = (),
) -> Question:
    """The question for permissions asked for before they are needed.

    Every finding must have a rule: what cannot be remembered cannot be asked ahead.
    """
    rules = [r for r in (rule_for(f.fact, asker.project) for f in findings) if r]
    items = [
        {"id": str(n), "says": _one_line(rule.says), "warning": _one_line(_warning(f.fact))}
        for n, (rule, f) in enumerate(zip(rules, findings, strict=True), 1)
    ]
    lines = [
        PermissionLine(
            label=i["id"], text=f"{i['says']} ({i['warning']})" if i["warning"] else i["says"]
        )
        for i in items
    ]
    lines += [PermissionLine(label="Note", text=n) for n in notes]
    safe = [i["id"] for i in items if not i["warning"]]
    covers = "all of it" if len(safe) == len(items) else f"{', '.join(safe)}"
    prompt = PermissionInterrupt(
        title="Allow several things at once",
        agent=asker.agent,
        lines=_shown_as_text(lines),
        reason=_one_line(action.reason),
        choices=[
            # Without a chat there is nothing to remember it in.
            *(
                [PermissionChoice(answer=SESSION, label="Allow in this chat", covers=covers)]
                * bool(asker.session_id)
            ),
            PermissionChoice(answer=PROJECT, label="Always in this project", covers=covers),
            PermissionChoice(answer=REFUSE, label="Don't allow"),
        ],
        tool=action.tool,
        serious=True,
        items=items,
        session_id=asker.session_id,
        agent_path=asker.agent_path,
    )
    return Question(prompt.to_interrupt_dict(), tuple(rules), ahead=True)


def build(
    action: Action,
    findings: Sequence[Finding],
    *,
    asker: Asker,
    server_tools: Sequence[McpToolInfo] = (),
    notes: Sequence[str] = (),
) -> Question:
    """The question for everything in *findings* that needs an answer."""
    lines = [line for f in findings for line in _lines(f, asker.project)]
    lines += [PermissionLine(label=s.label, text=s.text, block=s.block) for s in action.shown]
    lines += [PermissionLine(label="Note", text=n) for n in notes]
    lines = _shown_as_text(lines)

    rules: tuple[Rule, ...] = ()
    if all(f.verdict < Verdict.ASK_EVERY_TIME for f in findings):
        made = [rule_for(f.fact, asker.project) for f in findings]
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
        agent=asker.agent,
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
        session_id=asker.session_id,
        agent_path=asker.agent_path,
    )
    return Question(prompt.to_interrupt_dict(), rules, tuple(server_tools))
