"""The one place that says whether a tool call may go ahead.

Every tool of every agent comes through :meth:`Gateway.authorize` as an
:class:`~yuyutsava.permissions.facts.Action`. The answer is a :class:`Permit` for
exactly those facts, or a :class:`Refusal`.

Order, for each fact:

1. What is never allowed: a system folder, this program's own settings.
2. A saved rule that refuses, then one that asks, then one that allows. The
   chat's, the project's and the user's rules count together, so a broad "allow"
   never beats a "deny".
3. The zone table, or what this kind of call does by default.

Then, if anything needs an answer, **one** question about all of it.

Nothing has happened yet when the question is asked. A paused tool call starts
again from the top once it is answered, so the facts are worked out twice, and an
answer counts only if both times they were the same (``remember_question``): a
file swapped for a link while the question was open is not what the user allowed.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from yuyutsava.attachments.store import attachment_store
from yuyutsava.permissions import mcp_claims
from yuyutsava.permissions import question as q
from yuyutsava.permissions.describe import Place, describe, short_path
from yuyutsava.permissions.facts import (
    Action,
    Connect,
    Do,
    Fact,
    McpCall,
    ProjectSkill,
    Run,
    Touch,
    UseTool,
)
from yuyutsava.permissions.rules import ALLOW, ASK, DENY, Rule
from yuyutsava.permissions.store import LEVELS, Access, AccessStore, access_store
from yuyutsava.permissions.zones import Verdict, Zone, ZoneMap, is_within, real_path
from yuyutsava.ports.ask import AskUser
from yuyutsava.run_context import current_context
from yuyutsava.storage.paths import WorkspaceLayout, state_dir

logger = logging.getLogger("yuyutsava.permissions.gateway")


class NotPermitted(PermissionError):
    """Something other than what was allowed is about to happen."""


@dataclass(frozen=True)
class Permit:
    """Leave to do exactly what *action* says."""

    action: Action
    zones: ZoneMap
    #: For permissions asked ahead: what came of it, for the agent.
    said: str = ""

    def path(self, do: Do, path: str) -> Path:
        """The real path to use for *path*, if that is what was allowed.

        Followed again now: a question can stay open for hours, and a link can
        change in that time.
        """
        for fact in self.action.facts:
            if isinstance(fact, Touch) and fact.do is do and fact.path == path:
                if _real(do, path) == fact.real:
                    return Path(fact.real)
                raise NotPermitted(f"{path} changed since it was allowed")
        raise NotPermitted(f"{path} is not what was allowed")

    @property
    def run(self) -> Run:
        for fact in self.action.facts:
            if isinstance(fact, Run):
                return fact
        raise NotPermitted("no command was allowed")


@dataclass(frozen=True)
class Refusal:
    """No, and what the agent is told. ``by_user`` when a person said it."""

    message: str
    by_user: bool = False


def _chosen_level() -> str:
    """The level the user set for everything, read each time so a change counts at once."""
    level = os.environ.get("YUYUTSAVA_PERMISSIONS_LEVEL", "").strip().lower()
    return level if level in LEVELS else "standard"


def _real(do: Do, path: str) -> str:
    """Where *path* leads; for a delete, the link itself rather than its target."""
    if do is not Do.DELETE:
        return real_path(path)
    return os.path.join(real_path(os.path.dirname(path)), os.path.basename(path))


#: The permit of the tool call being run. Set by the policy around a call, read by
#: the tool, which runs in the same context.
_permit: ContextVar[Permit | None] = ContextVar("yuyutsava_permit", default=None)


def current_permit(tool: str) -> Permit | None:
    """The permit the running call of *tool* was given, if it came through the policy."""
    permit = _permit.get()
    return permit if permit is not None and permit.action.tool == tool else None


def set_permit(permit: Permit | None) -> None:
    _permit.set(permit)


@dataclass
class _Turn:
    """What was refused since the user last wrote, so it is not tried another way."""

    marker: str = ""
    refused: list[Fact] = field(default_factory=list)


class Gateway:
    """Decides for one project. Agents working in it share one."""

    def __init__(
        self,
        project: Path,
        *,
        layout: WorkspaceLayout | None = None,
        scratch: Path | None = None,
        store: AccessStore | None = None,
        ask: AskUser | None = None,
        sandbox_ready: Callable[[], bool] = lambda: False,
        say_yes: bool = False,
    ) -> None:
        """*say_yes* answers "yes, once" where a person would be asked, for a run
        nobody watches (``--no-permission-check``). It does not answer for what
        is asked every time, and nothing makes a "never" possible."""
        self.project = project
        self._layout = layout or WorkspaceLayout.for_workspace(project)
        self._scratch = scratch or self._layout.sandbox
        self._store = store
        self._ask = ask
        self.sandbox_ready = sandbox_ready
        self._say_yes = say_yes
        self._turns: dict[str, _Turn] = {}
        #: The command with that number in that chat, and whether it is sandboxed.
        self.running_command: Callable[[str, int], tuple[str, bool] | None] = lambda *_: None

    @property
    def store(self) -> AccessStore:
        return self._store or access_store()

    # -- what is saved -----------------------------------------------------

    def _saved(self, session: str) -> list[Access]:
        files = [self.store.rules_file, self.store.project_file(str(self.project))]
        files += [self.store.session_file(session)] if session else []
        return [self.store.access(f) for f in files]

    def zones(self, session: str = "") -> ZoneMap:
        everywhere = self.store.access(self.store.zones_file)
        added = [f for a in (everywhere, *self._saved(session)) for f in a.folders]
        return ZoneMap.for_project(
            self.project,
            (self._scratch, self._layout.tmp),
            own=(self._layout.mcp_config,),
            added=added,
            extra=everywhere.zones,
        )

    def level(self, session: str = "") -> str:
        """The chat's level, else the project's, else the user's."""
        saved = self._saved(session)
        return next((a.level for a in reversed(saved) if a.level), "") or _chosen_level()

    # -- deciding ----------------------------------------------------------

    def _by_rule(self, fact: Fact, rules: Sequence[Rule], agent: str) -> str:
        said = {r.decision for r in rules if r.covers(fact, agent)}
        return next((d for d in (DENY, ASK, ALLOW) if d in said), "")

    def _default(self, fact: Fact, zones: ZoneMap, level: str) -> q.Finding:
        """What happens to *fact* when no rule is about it."""
        match fact:
            case Touch():
                placed = zones.place(fact)
                verdict = placed.verdict
                if fact.do is Do.DELETE and fact.whole_folder:
                    if is_within(real_path(str(state_dir())), fact.real):
                        return q.Finding(fact, Verdict.NEVER, "it holds YUYUTSAVA's own settings")
                if fact.do is not Do.READ and placed.zone is not Zone.SCRATCH:
                    if level == "read_only":
                        return q.Finding(fact, Verdict.NEVER, "this chat may only read")
                    if level == "careful":
                        verdict = max(verdict, Verdict.ASK)
                return q.Finding(fact, verdict, placed.zone_name)
            case Run():
                return self._default_run(fact, zones, level)
            case Connect() | McpCall() | UseTool() | ProjectSkill():
                return q.Finding(fact, Verdict.ASK)

    def _as_it_runs(self, fact: Fact) -> Fact:
        """A sandboxed command on a computer with no sandbox is an ordinary one.

        Decided about as what it is, so a saved "allowed in the sandbox" does not
        let it run with all of the user's rights.
        """
        if isinstance(fact, Run) and fact.sandboxed and not self.sandbox_ready():
            return replace(fact, sandboxed=False, delete_in=(), hosts=())
        return fact

    def _default_run(self, run: Run, zones: ZoneMap, level: str) -> q.Finding:
        if level == "read_only":
            return q.Finding(run, Verdict.NEVER, "this chat may only read")
        if run.admin or run.typed_into:
            return q.Finding(run, Verdict.ASK_EVERY_TIME)
        if not run.sandboxed:
            why = "" if self.sandbox_ready() else _NO_SANDBOX
            return q.Finding(run, Verdict.ASK, why=why)
        for folder in run.delete_in:
            placed = zones.place(Touch(Do.DELETE, folder, folder, whole_folder=True))
            if placed.verdict is Verdict.NEVER or placed.zone is Zone.OUTSIDE:
                return q.Finding(
                    run,
                    Verdict.NEVER,
                    f"a command in the sandbox cannot delete in {short_path(folder)}",
                )
        needs_more = run.hosts or any(
            zones.place(Touch(Do.DELETE, f, f)).zone is not Zone.SCRATCH for f in run.delete_in
        )
        asks = needs_more or level == "careful"
        return q.Finding(run, Verdict.ASK if asks else Verdict.ALLOW)

    def _judge(
        self,
        fact: Fact,
        zones: ZoneMap,
        rules: Sequence[Rule],
        level: str,
        agent: str,
        session: str,
    ) -> q.Finding:
        found = self._default(fact, zones, level)
        if found.verdict is Verdict.NEVER:
            return found
        if isinstance(fact, Touch) and fact.do is Do.READ and self._was_given(fact, session):
            return q.Finding(fact, Verdict.ALLOW, found.where)
        said = self._by_rule(fact, rules, agent)
        if said == DENY:
            return q.Finding(fact, Verdict.NEVER, "a saved rule says no")
        if said == ASK:
            return q.Finding(fact, max(found.verdict, Verdict.ASK), found.where, found.why)
        if said == ALLOW and found.verdict is Verdict.ASK:
            return q.Finding(fact, Verdict.ALLOW, found.where)
        return found

    def _was_given(self, touch: Touch, session: str) -> bool:
        """Whether the user attached this file to this chat: given to be looked at."""
        return bool(session) and attachment_store().given_to(session, Path(touch.real))

    # -- one call ----------------------------------------------------------

    async def authorize_call(
        self,
        tool: str,
        args: Mapping[str, Any],
        *,
        agent: str,
        mcp: McpCall | None = None,
        call_id: str = "",
        turn: str = "",
        ask: AskUser | None = None,
    ) -> Permit | Refusal:
        """:meth:`authorize` for a tool by its name and arguments."""
        session = current_context().get("session_id") or ""
        place = Place(self.project.resolve(), lambda n: self.running_command(session, n))
        action = await asyncio.to_thread(describe, tool, args, place, mcp=mcp)
        return await self.authorize(action, agent=agent, call_id=call_id, turn=turn, ask=ask)

    async def authorize(
        self,
        action: Action,
        *,
        agent: str,
        call_id: str = "",
        turn: str = "",
        ask: AskUser | None = None,
    ) -> Permit | Refusal:
        """Decide about *action*, asking the user if that is what it takes.

        *turn* names the user's message being worked on; a new one clears what
        was refused. *call_id* ties an answer to the call it was given for.
        """
        context = current_context()
        session = context.get("session_id") or ""
        facts = await asyncio.to_thread(lambda: tuple(map(self._as_it_runs, action.facts)))
        action = replace(action, facts=facts)
        zones, findings, notes = await asyncio.to_thread(self._look, action, session, agent)
        if action.ahead:
            return await self._ahead(
                action, findings, notes, zones, agent, call_id, ask, turn, context
            )

        never = next((f for f in findings if f.verdict is Verdict.NEVER), None)
        if never is not None:
            self._log(action, agent, session, "refused", never.where)
            return Refusal(f"Not allowed: {_words(never.fact)} ({never.where}).")

        asking = [f for f in findings if f.verdict is not Verdict.ALLOW]
        if not asking:
            if action.facts:
                self._log(action, agent, session, "allowed", "")
            return Permit(action, zones)

        state = self._turn(session, turn)
        if any(_same_target(f.fact, r) for f in asking for r in state.refused):
            self._log(action, agent, session, "refused", "the user said no to this")
            return Refusal(_SAID_NO, by_user=True)

        if self._say_yes and all(f.verdict is Verdict.ASK for f in asking):
            self._log(action, agent, session, "allowed", "--no-permission-check")
            return Permit(action, zones)
        return await self._put(action, asking, notes, zones, state, agent, call_id, ask, context)

    async def _ahead(  # noqa: PLR0913 — one question, everything it needs
        self,
        action: Action,
        findings: list[q.Finding],
        notes: list[str],
        zones: ZoneMap,
        agent: str,
        call_id: str,
        ask: AskUser | None,
        turn: str,
        context: Mapping[str, Any],
    ) -> Permit | Refusal:
        """Ask for several permissions before they are needed.

        What can never be allowed, and what is asked every time, is left out: a
        remembered yes would not count for it.
        """
        session = context.get("session_id") or ""
        refused = self._turn(session, turn).refused
        asking, have, left = [], [], []
        for f in findings:
            if f.verdict is Verdict.ALLOW:
                have.append(f)
            elif (
                f.verdict is Verdict.ASK
                and q.rule_for(f.fact)
                and not any(_same_target(f.fact, r) for r in refused)
            ):
                asking.append(f)
            else:
                left.append(f)
        said = [f"Already allowed: {_listed(have)}."] if have else []
        if left:
            said.append(f"Cannot be allowed ahead: {_listed(left)}.")
        if not asking:
            return Permit(action, zones, " ".join(said) or "Nothing here needs a permission.")
        if self._say_yes:
            return Permit(action, zones, "Nothing asks in this run.")
        granted = await self._put(
            action, asking, notes, zones, self._turn(session, turn), agent, call_id, ask, context
        )
        if isinstance(granted, Refusal):
            return granted
        return replace(granted, said=" ".join([granted.said, *said]))

    async def _put(  # noqa: PLR0913 — one question, everything it needs
        self,
        action: Action,
        asking: list[q.Finding],
        notes: list[str],
        zones: ZoneMap,
        state: _Turn,
        agent: str,
        call_id: str,
        ask: AskUser | None,
        context: Mapping[str, Any],
    ) -> Permit | Refusal:
        session = context.get("session_id") or ""
        asker = ask or self._ask
        if asker is None:
            self._log(action, agent, session, "refused", "nobody to ask")
            return Refusal("This needs the user's permission and nobody is there to give it.")

        fingerprint = action.fingerprint()
        if session and call_id:
            file = self.store.session_file(session)
            before = (await asyncio.to_thread(self.store.access, file)).asked.get(call_id)
            if before not in (None, fingerprint):
                self._log(action, agent, session, "refused", "changed while the question was open")
                return Refusal(
                    "This changed while the user was being asked about it, so their answer does "
                    "not count for it. Look again at what is there now."
                )
            if before is None:
                await asyncio.to_thread(self.store.remember_question, session, call_id, fingerprint)

        path = context.get("agent_path") or ""
        asker_is = q.Asker(
            agent=agent,
            session_id=session or None,
            agent_path=path if not agent or path.endswith(agent) else f"{path}/{agent}".strip("/"),
            project=real_path(str(self.project)),
        )
        server = next((f.fact.server for f in asking if isinstance(f.fact, McpCall)), "")
        if action.ahead:
            question = q.build_ahead(action, asking, asker=asker_is, notes=notes)
        else:
            tools = mcp_claims.tools_of(server) if server else ()
            question = q.build(action, asking, asker=asker_is, server_tools=tools, notes=notes)
        answer = q.parse_answer(await asker.ask(question.prompt))
        if not answer.allowed:
            state.refused += [f.fact for f in asking]
            self._log(action, agent, session, "refused", "the user said no")
            told = f" They said: {answer.note}" if answer.note else ""
            return Refusal(_SAID_NO + told, by_user=True)
        saved = question.saved_by(answer)
        if action.ahead and not saved:
            self._log(action, agent, session, "refused", "the user picked nothing")
            return Refusal(_SAID_NO, by_user=True)
        if saved:
            await asyncio.to_thread(self._save, answer.keep, session, saved)
        self._log(action, agent, session, "allowed", f"the user, {answer.keep or 'once'}")
        if not action.ahead:
            return Permit(action, zones)
        said = f"Allowed: {'; '.join(r.says for r in saved)}."
        not_picked = [r.says for r in question.rules if r not in saved]
        if not_picked:
            said += f" The user did not allow: {'; '.join(not_picked)}."
        return Permit(action, zones, said)

    def _look(
        self, action: Action, session: str, agent: str
    ) -> tuple[ZoneMap, list[q.Finding], list[str]]:
        """Everything that reads the disk: the saved files, then each fact."""
        zones = self.zones(session)
        level = self.level(session)
        rules = [r for a in self._saved(session) for r in a.rules]
        findings = [self._judge(f, zones, rules, level, agent, session) for f in action.facts]
        problems = self.store.problems(project=str(self.project), session=session)
        if problems:
            findings = [
                q.Finding(f.fact, Verdict.ASK, f.where)
                if f.verdict is Verdict.ALLOW and not _in_scratch(f.fact, zones)
                else f
                for f in findings
            ]
        notes = [
            f"Your saved permissions in {short_path(str(p.file))} are not used: {p.why}. "
            "See `yuyutsava permissions`."
            for p in problems
        ]
        return zones, findings, notes

    def _save(self, keep: str, session: str, rules: Sequence[Rule]) -> None:
        if keep == q.SESSION and session:
            path, about = self.store.session_file(session), session
        elif keep == q.PROJECT:
            path, about = self.store.project_file(str(self.project)), str(self.project)
        else:
            return
        for rule in rules:
            self.store.add_rule(path, rule, about=about)

    def _turn(self, session: str, marker: str) -> _Turn:
        state = self._turns.setdefault(session, _Turn())
        if marker and state.marker != marker:
            state.marker, state.refused = marker, []
        return state

    def _log(self, action: Action, agent: str, session: str, decision: str, why: str) -> None:
        facts = [_words(f) for f in action.facts]
        logger.debug("%s: %s | %s | %s", decision, action.tool, "; ".join(facts), why)
        self.store.log(
            {
                "decision": decision,
                "why": why,
                "tool": action.tool,
                "what": facts,
                "agent": agent,
                "chat": session,
                "project": str(self.project),
            }
        )


_NO_SANDBOX = "There is no sandbox on this computer. `yuyutsava permissions` says how to get one."

#: Not a word about another way: the user meant the thing, not the tool.
_SAID_NO = (
    "The user said no to this. Do not try to get it done another way. "
    "Go on without it, or ask them what they would like instead."
)


def _listed(findings: Sequence[q.Finding]) -> str:
    return "; ".join(_words(f.fact) for f in findings)


def _in_scratch(fact: Fact, zones: ZoneMap) -> bool:
    return isinstance(fact, Touch) and zones.place(fact).zone is Zone.SCRATCH


def _same_target(fact: Fact, refused: Fact) -> bool:
    """Whether *fact* is after what the user just refused, by whatever tool."""
    match fact, refused:
        case Touch(), Touch():
            return is_within(fact.real, refused.real) or (
                fact.whole_folder and is_within(refused.real, fact.real)
            )
        case Run(), Run():
            return fact.command == refused.command
        case _:
            return fact == refused


def _words(fact: Fact) -> str:
    """One line for the log and for the agent."""
    match fact:
        case Touch():
            return f"{fact.do.value} {fact.real}"
        case Run():
            how = "as administrator" if fact.admin else "sandboxed" if fact.sandboxed else "outside"
            more = [f"delete in {', '.join(fact.delete_in)}"] if fact.delete_in else []
            more += [f"connect to {', '.join(fact.hosts)}"] if fact.hosts else []
            if fact.typed_into:
                return f"type {fact.command!r} into {fact.typed_into!r}"
            return f"run {fact.command!r} ({', '.join([how, *more])})"
        case Connect():
            return f"open {fact.url}"
        case McpCall():
            return f"{fact.server}: {fact.tool}"
        case UseTool():
            return f"use {fact.tool}"
        case ProjectSkill():
            return f"follow the project's skill {fact.name}"
