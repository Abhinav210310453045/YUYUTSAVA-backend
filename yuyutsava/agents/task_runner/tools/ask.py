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

        ctx = current_context()
        parent_path = ctx.get("agent_path") or "orchestrator"
        # Override agent_path so the UI knows which subagent (not just "orchestrator")
        # is the asker. When agent_name is the default "agent" (no subagent), keep
        # the parent path unchanged.
        if agent_name and agent_name != "agent" and not parent_path.endswith(f"/{agent_name}"):
            ctx = {**ctx, "agent_path": f"{parent_path}/{agent_name}"}
        payload = {
            "type": "user_question",
            "question": asked[0].question,
            "options": [o.label for o in asked[0].options],
            "questions": [q.model_dump() for q in asked],
            **ctx,
        }
        response: str = interrupt(payload)
        return json.dumps({"status": "success", "result": {"response": response}})

    return [
        tr_ask_user,
    ]
