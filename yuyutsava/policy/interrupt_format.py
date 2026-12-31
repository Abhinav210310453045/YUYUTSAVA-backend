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
        lines += ["", f"If you allow more than once: {covers}"]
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
