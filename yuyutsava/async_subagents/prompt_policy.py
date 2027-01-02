"""What the model is told about working with background tasks.

deepagents tells it to report each task's id, never to shorten it, and to check on a task
only when asked, for in deepagents nothing comes back by itself. Here it does
(:mod:`yuyutsava.async_subagents.results`), and an id is noise to a person. So its block
is replaced by ours, the way :class:`FilesystemPromptPolicy` drops the filesystem one.

What starting one returns is an id and nothing else. With several started in one go, a
model later sent new instructions to the wrong one, so the answer also says what it is for.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import ToolMessage
from langgraph.types import Command

from yuyutsava.policy.base import Policy
from yuyutsava.policy.types import ModelCall, ToolCall

#: The heading deepagents' block starts with.
_ANCHOR = "## Async subagents"
#: Where its list of the subagents there are begins, which stays.
_ROSTER = "Available async subagent types"

#: Enough of a task's description to tell it from the others.
_ABOUT_CHARS = 200

BACKGROUND_WORK = """\
## Subagents work in the background

`start_async_task` starts one and returns at once. You and the user carry on meanwhile.

- Start everything that can be done side by side in one go. Give each a complete
  description: it sees nothing of this conversation.
- Then say in a sentence what you started, and end your turn, or go on with work that
  does not need the results. Never wait for them, and never check in a loop.
- **Results come to you by themselves**, in a message that starts with "[background
  task]". When the last one is in, go on with what the user asked for.
- When the user writes while tasks run, answer them. Never start again what is already
  running.
- `list_async_tasks` and `check_async_task` are for when the user asks how it is going.
  `update_async_task` gives a running task new instructions, `cancel_async_task` stops it.
- Commands can go on in the background as well: `background="job"` for one that takes
  longer than a minute or several side by side, `background="server"` for one that is
  meant to keep running. The same goes for them: you are told when a job ends, so read a
  command with `tr_command_output` only when you need something now, like whether a server
  is ready or what a program asks. Stop a server you no longer need.
- Call a task by what it does. Never show an id: the user sees tasks and commands
  numbered."""


class BackgroundWorkPolicy(Policy):
    """Put our words about background tasks in the place of deepagents' own."""

    name = "BackgroundWorkPolicy"

    async def after_tool(self, call: ToolCall, result: Any) -> Any:
        if call.resolved_tool != "start_async_task" or not isinstance(result, Command):
            return result
        about = " ".join(str(call.args.get("description") or "").split())[:_ABOUT_CHARS]
        update = result.update if isinstance(result.update, dict) else {}
        for message in update.get("messages") or []:
            if about and isinstance(message, ToolMessage) and isinstance(message.content, str):
                message.content += f"\nThis is the one for: {about}"
        return result

    async def revise_model_call(self, call: ModelCall) -> None:
        for index, text in call.text_blocks():
            if _ANCHOR in text:
                roster = text[text.index(_ROSTER) :] if _ROSTER in text else ""
                call.rewrite_system_block(index, f"{BACKGROUND_WORK}\n\n{roster}".strip())


__all__ = ["BACKGROUND_WORK", "BackgroundWorkPolicy"]
