"""TaskRunner tools: Asking the user a question mid-task.

Split out of the 609-line ``bind_tools`` (`R-RDB-02`); the factory in
``__init__`` assembles the families.
"""

from __future__ import annotations

import json
import logging

from langchain_core.tools import BaseTool, tool
from langgraph.types import interrupt

from yuyutsava.agents.task_runner.tools.support import (
    ToolContext,
)
from yuyutsava.models.interrupts import AskQuestion
from yuyutsava.permissions import Refusal
from yuyutsava.permissions.gateway import current_permit
from yuyutsava.run_context import current_context

_log = logging.getLogger("yuyutsava.agents.task_runner.tools.ask")


def _asked(
    question: str, options: list[str] | None, questions: list[AskQuestion] | None
) -> list[AskQuestion]:
    """What the call asks, whichever way it was written."""
    if questions:
        return [AskQuestion.model_validate(q) for q in questions]
    if not question.strip():
        return []
    return [AskQuestion.model_validate({"question": question, "options": options or []})]


def make_ask_tools(ctx: ToolContext) -> list[BaseTool]:
    """Build the ask tools bound to one workspace."""
    agent_name = ctx.agent_name

    @tool
    async def tr_ask_user(
        question: str = "",
        options: list[str] | None = None,
        questions: list[AskQuestion] | None = None,
    ) -> str:
        """Ask the user something only they can decide, and wait for the answer.

        The user sees a popup and can always type their own answer. Use it when
        you need a choice between approaches, a value you cannot find yourself,
        or confirmation before an irreversible action. Don't ask what you can
        find out with your tools.

        For one quick question pass ``question`` and ``options``. To explain the
        choices, or to ask a few related things at once, pass ``questions``.

        Args:
            question: One question to show the user.
            options: Suggested answers to that question, as short labels.
            questions: Instead of the two above, 1 to 4 questions asked together.

        Returns:
            JSON: {status, result: {response: <user's answer>}}. Several answers
            come back one per line, as "<header>: <answer>".
        """
        asked = _asked(question, options, questions)
        if not asked:
            return json.dumps({"status": "error", "error": "Nothing was asked: give a question."})

        context = current_context()
        parent_path = context.get("agent_path") or "orchestrator"
        # Override agent_path so the UI knows which subagent (not just "orchestrator")
        # is the asker. When agent_name is the default "agent" (no subagent), keep
        # the parent path unchanged.
        if agent_name and agent_name != "agent" and not parent_path.endswith(f"/{agent_name}"):
            context = {**context, "agent_path": f"{parent_path}/{agent_name}"}
        payload = {
            "type": "user_question",
            "question": asked[0].question,
            "options": [o.label for o in asked[0].options],
            "questions": [q.model_dump() for q in asked],
            **context,
        }
        response: str = interrupt(payload)
        return json.dumps({"status": "success", "result": {"response": response}})

    @tool
    async def tr_request_access(  # noqa: PLR0913 — one list for each kind of permission
        reason: str,
        read: list[str] | None = None,
        write: list[str] | None = None,
        commands: list[str] | None = None,
        folder: str = "",
        delete: list[str] | None = None,
        hosts: list[str] | None = None,
        mcp_tools: list[str] | None = None,
    ) -> str:
        """Ask for several permissions in one question, before starting work that needs them.

        Use it when a task will ask three times or more: a folder outside the workspace,
        a few commands, several tools of one connector. The user ticks what they allow,
        for this chat or this project. Nothing runs now: call the tools afterwards as
        usual. Ask for what the task needs and no more. Private files (.env, keys) and
        administrator commands always ask by themselves and cannot be named here.

        Args:
            reason: What you are about to do, for the user.
            read: Files or folders outside the workspace to read.
            write: Files or folders outside the workspace to change files in.
            commands: Commands to run in the sandbox, as you will run them.
            folder: The folder you will run those commands in.
            delete: Workspace folders those commands may delete and rename in; without
                commands, what tr_delete_file may delete.
            hosts: Websites those commands may connect to; without commands, the ones
                tr_fetch_url may download from.
            mcp_tools: Names of connector tools, like "github__create_issue".

        Returns:
            JSON: {status, result: {said: <what was allowed and what was not>}}.
        """
        name = "tr_request_access"
        permit = current_permit(name)
        if permit is None:
            wishes = {
                "reason": reason,
                "read": read,
                "write": write,
                "commands": commands,
                "folder": folder,
                "delete": delete,
                "hosts": hosts,
                "mcp_tools": mcp_tools,
            }
            found = await ctx.agent.gateway.authorize_call(name, wishes, agent=agent_name)
            if isinstance(found, Refusal):
                return json.dumps({"status": "denied", "error": found.message})
            permit = found
        return json.dumps(
            {"status": "success", "result": {"said": permit.said}}, ensure_ascii=False
        )

    return [
        tr_ask_user,
        tr_request_access,
    ]
