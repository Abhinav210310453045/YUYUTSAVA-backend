"""The words people type to answer a permission question.

Shared by the terminal, ``yuyutsava attach`` and the daemon's terminal channel, so
``y`` means the same everywhere. What the words then allow is decided by the
gateway (:func:`yuyutsava.permissions.question.parse_answer`). Standard library
only: these surfaces load early.
"""

from __future__ import annotations

import json
import re

_ALLOW_ONCE = frozenset({"approve", "approve_once", "once", "a", "y", "yes", "ok", "allow"})
_ALLOW_SESSION = frozenset({"session", "approve_session", "chat", "s"})
_ALLOW_PROJECT = frozenset({"project", "approve_project", "always", "p"})
_REJECT = frozenset({"reject", "no", "n", "r", "deny", "cancel"})

#: ``s 1 3``, ``p read``: picks that no sentence starts with.
_PLAIN_PICK = re.compile(r"\d+|read|all")
_NAME = re.compile(r"[\w.:/-]+")


def _word(text: str) -> str | None:
    if text in _ALLOW_SESSION:
        return "approve_session"
    if text in _ALLOW_PROJECT:
        return "approve_project"
    if text in _ALLOW_ONCE:
        return "approve"
    if text in _REJECT:
        return "reject"
    return None


def decision_token(answer: str | None, *, names: bool = False) -> str | None:
    """Map what was typed to the reply to send, or ``None`` if it is not a decision
    (so a normal chat message isn't swallowed as an approval).

    One word gives ``approve``, ``approve_session``, ``approve_project`` or
    ``reject``. ``s`` or ``p`` with picks after it (``s read``, ``p 1 3``) gives the
    JSON form. *names* also takes names of tools, where only an answer is expected.
    """
    words = (answer or "").replace(",", " ").split()
    if not words:
        return None
    token, picks = _word(words[0].lower()), words[1:]
    if not picks:
        return token
    allowed = _NAME if names else _PLAIN_PICK
    if token not in ("approve_session", "approve_project"):
        return None
    if not all(allowed.fullmatch(p) for p in picks):
        return None
    return json.dumps({"answer": token.removeprefix("approve_"), "pick": picks})


def answer_of(token: str) -> str:
    """``approve``, ``session``, ``project`` or ``reject`` from what
    :func:`decision_token` gave."""
    if token.startswith("{"):
        return str(json.loads(token)["answer"])
    return token.removeprefix("approve_")


def is_permission_ask(options: list[str] | None) -> bool:
    """True when an ask's options are an approve/reject permission prompt.

    A subset check (not equality): the options that remember are only there when
    the question can say what they would allow, and one that asks ahead has no "once".
    """
    opts = set(options or [])
    return "reject" in opts and bool(opts & {"approve", "session", "project"})


def permission_keys(options: list[str] | None) -> str:
    """The keys to press, e.g. ``[y] once  [s] this chat  [p] this project  [n] no``."""
    opts = set(options or [])
    keys = ["[y] allow once"] if "approve" in opts or not opts else []
    keys += ["[s] allow in this chat"] if "session" in opts else []
    keys += ["[p] always in this project"] if "project" in opts else []
    return "   ".join([*keys, "[n] don't allow"])


__all__ = ["answer_of", "decision_token", "is_permission_ask", "permission_keys"]
