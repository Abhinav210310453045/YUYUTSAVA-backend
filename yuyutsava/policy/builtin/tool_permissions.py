"""Daily limits for metered tools, from ``~/.yuyutsava/permissions.json``.

``ws_*`` searches cost money at the service that answers them. The user can cap
how many a tool makes in a day::

    {
      "tool_categories": {
        "ws_exa_*":  { "daily_cap": 20 },
        "ws_*":      { "daily_cap": 50 }
      }
    }

Glob patterns use :mod:`fnmatch` semantics. The first matching entry wins, in
file order. The count is kept in ``state.db`` and starts over at UTC midnight
(cheap and predictable; no per-user timezone math). At the limit the tool returns
a refusal instead of running.

What an agent may *do* is not here. This file's ``"policy": "auto_approve"`` used
to skip the question for a whole tool; it is ignored since 1.0.0, and saved
permissions are in :mod:`yuyutsava.permissions.store`.
"""

from __future__ import annotations

import datetime as _dt
import fnmatch
import json
import logging
from pathlib import Path

from yuyutsava.storage.events.roles import ToolCallCounter
from yuyutsava.storage.paths import state_dir

logger = logging.getLogger("yuyutsava.policy.builtin.tool_permissions")


def _read_cap(pattern: str, body: object) -> int | None:
    if not isinstance(body, dict):
        logger.warning("permissions.json: %r is not a dict; skipping", pattern)
        return None
    if str(body.get("policy", "")).lower() == "auto_approve":
        logger.warning(
            "permissions.json: 'auto_approve' for %r is no longer used. Allow it when asked, "
            "or see `yuyutsava permissions`.",
            pattern,
        )
    cap = body.get("daily_cap")
    try:
        return int(cap) if cap is not None else None
    except (TypeError, ValueError):
        logger.warning("permissions.json: bad daily_cap %r for %r", cap, pattern)
        return None


def load_daily_caps(path: Path | None = None) -> dict[str, int]:
    """Pattern → searches a day, in file order. Empty when there is no file."""
    path = path or state_dir() / "permissions.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {path}: {exc}") from exc
    listed = raw.get("tool_categories") or {}
    if not isinstance(listed, dict):
        logger.warning("permissions.json: tool_categories is not a dict; ignoring")
        return {}
    caps = {str(pattern): _read_cap(pattern, body) for pattern, body in listed.items()}
    return {pattern: cap for pattern, cap in caps.items() if cap is not None}


def today_utc() -> str:
    """The UTC date key used by the daily counter (``YYYY-MM-DD``)."""
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Cap enforcer — used by the search-tool wrappers
# ---------------------------------------------------------------------------


class StorePolicyCapEnforcer:
    """:class:`_CapEnforcer` impl backed by :func:`load_daily_caps` + Store counters.

    Per call, look up the daily_cap for the tool. If unset, allow (no
    counting). If set, increment the per-day counter and refuse when the new
    count exceeds the cap. ``today_utc()`` defines the day boundary.
    """

    def __init__(self, caps: dict[str, int], store: ToolCallCounter) -> None:
        self._caps = caps
        # Was `object`, "kept untyped to avoid cycle". The cycle was real; the
        # fix is a Protocol, not an escape hatch — ToolCallCounter names the two
        # methods used here and imports nothing from the Store.
        self._store = store

    async def check_and_incr(self, tool_name: str) -> tuple[bool, str]:
        cap = next(
            (cap for p, cap in self._caps.items() if fnmatch.fnmatchcase(tool_name, p)), None
        )
        if cap is None:
            return True, ""
        day = today_utc()
        try:
            new_count = await self._store.incr_tool_call(tool_name, day)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001 — counter failure should not block work
            logger.warning("policy: counter incr failed for %s: %s — allowing", tool_name, exc)
            return True, ""
        if new_count > cap:
            return False, f"daily cap {cap} reached for {tool_name} on {day} (now {new_count})"
        return True, ""
