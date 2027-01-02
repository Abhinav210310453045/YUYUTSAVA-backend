"""Humanized permission / question cards for the chat REPL.

Turns the typed interrupt payloads (``permission``, ``user_question`` — see
``yuyutsava/models/interrupts.py``) into a card, e.g.::

    ▣ Run a command on your computer?
      Command:
        brew install jq
      Runs with: all of your rights, not in the sandbox
      The agent says: to read the JSON
      [y] allow once   [s] allow in this chat   [n] don't allow

The sentence builders are renderer-independent (plain strings) so the
ANSI fallback shares them; the rich ``Panel`` variant lives here too.
"""

from __future__ import annotations

from typing import Any

from rich.console import Console, Group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

from yuyutsava.cli.render.tool_format import sanitize
from yuyutsava.permissions.answers import permission_keys
from yuyutsava.policy.interrupt_format import (
    body_for_interrupt,
    covers_label,
    options_for_interrupt,
    pick_hint,
    title_for_interrupt,
)
from yuyutsava.text import visible


def headline(payload: dict[str, Any]) -> str:
    """One plain sentence saying what is being asked."""
    if payload.get("type") == "user_question":
        return sanitize(payload.get("title") or "The agent has a question")
    return sanitize(title_for_interrupt(payload)) + "?"


def print_ask_panel(console: Console, payload: dict[str, Any]) -> None:
    """Rich card for a permission/question interrupt."""
    itype = payload.get("type", "")

    if itype == "user_question":
        body = payload.get("body") or body_for_interrupt(payload)
        parts: list[Any] = []
        if body:
            parts.append(Markdown(str(body)))
        console.print(
            Panel(
                Group(*parts) if parts else Text(""),
                title=f"? {headline(payload)}",
                title_align="left",
                border_style="accent",
                padding=(0, 2),
            )
        )
        return

    parts = [_permission_line(line) for line in payload.get("lines") or []]
    if payload.get("agent"):
        parts.insert(0, Text(f"asked by {sanitize(payload['agent'])}", style="chrome"))
    if payload.get("reason"):
        said = visible(str(payload["reason"]))
        parts.append(Text.assemble(("The agent says: ", "chrome"), said))
    for choice in payload.get("choices") or []:
        if choice.get("covers"):
            covers = (f"{covers_label(payload)}: ", "chrome")
            parts.append(Text.assemble(covers, visible(str(choice["covers"]))))
            break
    if hint := pick_hint(payload):
        parts.append(Text(visible(hint), style="chrome"))
    parts.append(Text(permission_keys(options_for_interrupt(payload)), style="warn"))
    console.print(
        Panel(
            Group(*parts),
            title=f"▣ {headline(payload)}",
            title_align="left",
            border_style="warn",
            padding=(0, 2),
        )
    )


def _permission_line(line: dict[str, Any]) -> Any:
    """One fact: its label, then the text, never cut. Hidden characters are spelled out."""
    label, text = str(line.get("label", "")), visible(str(line.get("text", "")))
    if not line.get("block"):
        return Text.assemble((f"{label}: ", "chrome"), text)
    language = "bash" if label == "Command" else "text"
    code = Syntax(text, language, word_wrap=True, background_color="default")
    return Group(Text(f"{label}:", style="chrome"), code)
