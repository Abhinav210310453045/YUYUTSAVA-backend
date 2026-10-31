"""Tool result handling: size guard + error detection.

These are runtime concerns on the streaming path, not build-time concerns.
Extracted from ``core/engine.py`` so the engine factories stay slim.

The size guard is the last-resort backstop after per-tool truncation has had
its chance (e.g. tr_read_file embeds its own SuppressedContentNotice in
``result.truncation_notice``). Anything that still exceeds
``LIMITS.max_tool_result_chars`` lands here and gets a generic notice.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import ToolMessage

from yuyutsava.config.limits import LIMITS
from yuyutsava.models.tool_messages import (
    RecoveryHint,
    SuppressedContentNotice,
    SuppressedReason,
)


def guard_tool_result(content: str, tool_name: str) -> str:
    """Enforce the hard ceiling on tool results entering the LLM context.

    tr_read_file results are handled at the executor/agent layer — they already
    embed a SuppressedContentNotice in result.truncation_notice when has_more is
    True.  This function is the last-resort backstop for anything that still
    exceeds ``LIMITS.max_tool_result_chars`` after that processing.

    For tr_execute_in_sandbox stdout overflow a SuppressedContentNotice is
    injected into the result JSON so the LLM gets actionable recovery hints
    rather than a blind truncation.

    For any other tool a minimal notice stands in for the bulk payload.
    """
    if len(content) <= LIMITS.max_tool_result_chars:
        return content

    try:
        data = json.loads(content)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        # Not a JSON object (shouldn't happen for tr_* tools, but be safe).
        notice = SuppressedContentNotice(
            reason=SuppressedReason.UNKNOWN,
            original_size_chars=len(content),
            tool=tool_name,
            human_message=(
                f"Tool output was {len(content):,} chars and could not be parsed. "
                f"Re-run it in smaller pieces, or read the offloaded copy back."
            ),
            recovery=_generic_recovery(tool_name),
        )
        return json.dumps({"suppressed": True, "notice": notice.model_dump()})

    result = data.get("result") or {}

    # ── tr_execute_in_sandbox: inject notice into result, keep exit_code ──
    if tool_name in ("tr_execute_in_sandbox", "tr_grep"):
        command = ""
        if isinstance(result, dict):
            command = str(result.get("stdout", ""))[:80]  # best-effort for hint

        notice = SuppressedContentNotice.stdout_too_large(
            tool=tool_name,
            command=command,
            original_size_chars=len(content),
        )
        # Preserve exit_code and stderr (small); replace stdout with notice
        new_result: dict[str, Any] = {
            "kind": result.get("kind", "shell") if isinstance(result, dict) else "shell",
            "exit_code": result.get("exit_code") if isinstance(result, dict) else None,
            "stderr": str(result.get("stderr", "") or "")[:2_000]
            if isinstance(result, dict)
            else "",
            "stdout_notice": notice.model_dump(),
        }
        data["result"] = new_result
        return json.dumps(data)

    # ── all other tools: replace entire result with a generic notice ──────
    notice = SuppressedContentNotice(
        reason=SuppressedReason.UNKNOWN,
        original_size_chars=len(content),
        tool=tool_name,
        human_message=(
            f"Tool result was {len(content):,} chars — too large to pass to the LLM. "
            f"Re-run it in smaller pieces, or read the offloaded copy back."
        ),
        recovery=_generic_recovery(tool_name),
    )
    data["result"] = notice.model_dump()
    return json.dumps(data)


def _generic_recovery(tool_name: str) -> list[RecoveryHint]:
    """Concrete next moves for an oversized result of an unknown tool.

    An empty ``recovery`` list used to leave the model with nothing but "write
    large outputs to a file", which is not actionable for a tool that has
    already run. Anything this large was almost certainly offloaded first (the
    threshold is 20k chars against this 100k ceiling), so the artifact readers
    are the real recovery — and they page, so they can always finish the job.
    """
    return [
        RecoveryHint(
            action="read_offloaded_copy",
            description=(
                "If an earlier result for this tool carried an artifact_id, the full "
                "output is stored there: search it with ctx_grep_artifact, or page it "
                "with ctx_fetch_artifact."
            ),
            example='ctx_grep_artifact(artifact_id="art_…", pattern="<what you need>")',
        ),
        RecoveryHint(
            action="narrow_the_call",
            description=(
                f"Re-run {tool_name} over a smaller scope — one path instead of a tree, "
                "a narrower pattern, or with offset/limit if it paginates."
            ),
        ),
        RecoveryHint(
            action="redirect_to_file",
            description=(
                "For a command, write the output to a file in the sandbox and read it "
                "back in pages instead of returning it inline."
            ),
            example='tr_execute_in_sandbox(command="<cmd> > out.txt", …) then tr_read_file("out.txt", limit=200)',
        ),
    ]


_PREVIEW_CHARS = 600


def tool_preview(body: str) -> str:
    """The short form of a tool's output, the same live and in a reopened chat."""
    return body if len(body) <= _PREVIEW_CHARS else body[:_PREVIEW_CHARS] + " …[truncated]"


def is_tool_error(msg: ToolMessage, body: str) -> bool:
    """True when a ToolMessage represents a failure the user should see in red.

    Covers three cases:
      1. langchain set ``status='error'`` on the message (raised + caught).
      2. langchain's default fallback string `Error invoking tool ...`.
      3. Our tr_* JSON envelope with ``"status": "error"`` or ``"denied"``.
    """
    if getattr(msg, "status", None) == "error":
        return True
    if body.startswith("Error invoking tool"):
        return True
    stripped = body.lstrip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except (json.JSONDecodeError, ValueError):
            return False
        return isinstance(parsed, dict) and parsed.get("status") in ("error", "denied")
    return False
