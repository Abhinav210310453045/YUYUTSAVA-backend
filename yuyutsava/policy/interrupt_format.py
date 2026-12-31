"""Human-readable formatting for LangGraph ``interrupt()`` values.

A single place that turns a raw interrupt value (a permission, a question) into a clean ``title`` / ``body`` /
``options`` triple. Used by BOTH the orchestrator's ask handler
(:func:`yuyutsava.daemon.orchestrator_loop.make_ask_handler`) and the background
``AsyncTaskHealthWatcher`` so foreground and background asks render identically —
no raw-JSON blobs leaking into the CLI prompt or the UI ``AskCard``.

It lives beside :mod:`yuyutsava.policy.ask`, which raises these interrupts, and
imports only the standard library, so every layer that shows an ask can use it.
"""

from __future__ import annotations

import json


def _option_lines(question: dict) -> list[str]:
    return [
        f"   - {option.get('label', '')}: {option['description']}"
        for option in question.get("options") or []
        if option.get("description")
    ]


def _question_text(iv: dict) -> str:
    """What was asked, for a surface that shows plain text."""
    asked = iv.get("questions") or []
    if len(asked) <= 1 and not any(_option_lines(q) for q in asked):
        return iv.get("question", "")
    blocks = []
    for number, question in enumerate(asked, 1):
        text = question.get("question", "")
        head = f"{number}. {text}" if len(asked) > 1 else text
        blocks.append("\n".join([head, *_option_lines(question)]))
    return "\n\n".join(blocks)


def pick_hint(iv: dict) -> str:
    """How to answer about several things at once; empty when there is only one.

    The groups are the app's: a tool the server says can delete is in none of them.
    """
    if len(iv.get("items") or []) > 1:
        return "To choose yourself, add the numbers: s 1 2"
    tools = iv.get("server_tools") or []
    safe = [t for t in tools if not t.get("deletes")]
    reading = [t for t in safe if t.get("read_only")]
    ways = [f"s read: its {len(reading)} reading tools"] if len(reading) > 1 else []
    if len(safe) > max(len(reading), 1):
        ways.append(f"s all: all {len(safe)} that don't delete")
    if len(tools) > 1:
        ways.append("s and their names: the ones you name")
        names = [f"{t['name']} (can delete)" if t.get("deletes") else t["name"] for t in tools]
        more = f" and {len(names) - 40} more" if len(names) > 40 else ""
        ways.append(f"its tools: {', '.join(names[:40])}{more}")
    return (
        "\n".join(
            ["More of its tools at once, with s for this chat or p for this project:"]
            + [f"  {w}" for w in ways]
        )
        if ways
        else ""
    )


def covers_label(iv: dict) -> str:
    """What comes before the words for a remembered yes."""
    return "Allowing covers" if iv.get("items") else "If you allow more than once"


def _permission_text(iv: dict) -> str:
    """Every line of a permission question, for a surface that shows plain text."""
    lines: list[str] = []
    for line in iv.get("lines") or []:
        label, text = str(line.get("label", "")), str(line.get("text", ""))
        if line.get("block"):
            lines += [f"{label}:", *(f"    {part}" for part in text.splitlines() or [""])]
        else:
            lines.append(f"{label}: {text}")
    if iv.get("reason"):
        lines += ["", f"The agent says: {iv['reason']}"]
    covers = next((c["covers"] for c in iv.get("choices") or [] if c.get("covers")), "")
    if covers:
        lines += ["", f"{covers_label(iv)}: {covers}"]
    if hint := pick_hint(iv):
        lines += ["", hint]
    return "\n".join(lines)


def title_for_interrupt(iv: dict) -> str:
    if not isinstance(iv, dict):
        return "Permission request"
    if iv.get("type") == "user_question":
        return "A question for you"
    return iv.get("title") or "Permission request"


def body_for_interrupt(iv: dict) -> str:
    if not isinstance(iv, dict):
        return str(iv)
    t = iv.get("type", "")
    if t == "permission":
        return _permission_text(iv)
    if t == "user_question":
        return _question_text(iv)
    return iv.get("command") or iv.get("reason") or json.dumps(iv)[:300]


def options_for_interrupt(iv: dict) -> list[str]:
    """The answers on offer. A remembered one only when the question says what it covers."""
    if not isinstance(iv, dict):
        return ["approve", "reject"]
    t = iv.get("type", "")
    if t == "user_question":
        # One list can't answer several questions: those take a typed reply.
        return [] if len(iv.get("questions") or []) > 1 else list(iv.get("options") or [])
    if t == "permission":
        return [c["answer"] for c in iv.get("choices") or []] or ["approve", "reject"]
    return ["approve", "reject"]
