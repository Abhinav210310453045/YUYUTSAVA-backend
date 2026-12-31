"""The words people type to answer a permission question.

Shared by the terminal, ``yuyutsava attach`` and the daemon's terminal channel, so
``y`` means the same everywhere. What the words then allow is decided by the
gateway (:func:`yuyutsava.permissions.question.parse_answer`). Standard library
only: these surfaces load early.
"""

from __future__ import annotations

_ALLOW_ONCE = frozenset({"approve", "approve_once", "once", "a", "y", "yes", "ok", "allow"})
_ALLOW_SESSION = frozenset({"session", "approve_session", "chat", "s"})
_ALLOW_PROJECT = frozenset({"project", "approve_project", "always", "p"})
_REJECT = frozenset({"reject", "no", "n", "r", "deny", "cancel"})


def decision_token(answer: str | None) -> str | None:
    """Map a bare word to the response token to send, or ``None`` if not a
    decision word (so a normal chat message isn't swallowed as an approval).

    Returns one of ``approve`` / ``approve_session`` / ``approve_project`` /
    ``reject``.
    """
    a = (answer or "").strip().lower()
    if a in _ALLOW_SESSION:
        return "approve_session"
    if a in _ALLOW_PROJECT:
        return "approve_project"
    if a in _ALLOW_ONCE:
        return "approve"
    if a in _REJECT:
        return "reject"
    return None


def is_permission_ask(options: list[str] | None) -> bool:
    """True when an ask's options are an approve/reject permission prompt.

    A subset check (not equality): the options that remember are only there when
    the question can say what they would allow.
    """
    opts = set(options or [])
    return "approve" in opts and "reject" in opts


def permission_keys(options: list[str] | None) -> str:
    """The keys to press, e.g. ``[y] once  [s] this chat  [p] this project  [n] no``."""
    opts = set(options or [])
    keys = ["[y] allow once"]
    keys += ["[s] allow in this chat"] if "session" in opts else []
    keys += ["[p] always in this project"] if "project" in opts else []
    return "   ".join([*keys, "[n] don't allow"])


__all__ = ["decision_token", "is_permission_ask", "permission_keys"]
