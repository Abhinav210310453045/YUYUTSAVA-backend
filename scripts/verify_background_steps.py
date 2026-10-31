"""Does a background task show its steps as it runs, or only a summary at the end?

Watches the next background task on a running daemon, sampling its log once a
second, and prints each step as it appears. It starts nothing and calls no
model: run it, then start a task in the app or the terminal.

It exists because the log once stayed empty for a task's whole life and filled
in one go when it finished, which looks fine if you only look afterwards.

Exit code: 0 steps came through live, 1 only at the end, 2 could not tell.

Run:  .venv/bin/python scripts/verify_background_steps.py [--port 7654] [--wait 120]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request

ENDED = ("success", "error", "cancelled", "timeout")
RUNNING = ("queued", "running", "awaiting_user")
LIVE, AT_THE_END, TOO_SHORT = "live", "at the end", "too short"
#: Fewer steps than this can't show the difference.
ENOUGH_STEPS = 3
#: A task's steps must have grown this many times while it ran.
ENOUGH_GROWTH = 2


def verdict(samples: list[tuple[str, int]]) -> str:
    """How the steps arrived, from ``(status, steps so far)`` taken over time."""
    if not samples or samples[-1][1] < ENOUGH_STEPS:
        return TOO_SHORT
    growth = 0
    previous = 0
    for status, steps in samples:
        if status in RUNNING and steps > previous:
            growth += 1
        previous = steps
    return LIVE if growth >= ENOUGH_GROWTH else AT_THE_END


def _get(base: str, path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=5) as reply:
        return json.load(reply)


def _next_task(base: str, wait: float) -> dict | None:
    """The first task that starts running from now on."""
    known = {t["task_id"] for t in _get(base, "/tasks/background")["tasks"]}
    deadline = time.time() + wait
    while time.time() < deadline:
        for task in _get(base, "/tasks/background")["tasks"]:
            if task["task_id"] not in known and task["status"] in RUNNING:
                return task
        time.sleep(0.5)
    return None


def _step_names(base: str, task_id: str) -> list[str]:
    messages = _get(base, f"/tasks/{task_id}/logs")["messages"]
    return [m["tool_name"] for m in messages if m["role"] == "tool_call"]


def watch(base: str, task_id: str) -> list[tuple[str, int]]:
    """Sample one task until it ends, printing its steps as they appear."""
    samples: list[tuple[str, int]] = []
    started = time.time()
    while True:
        tasks = _get(base, "/tasks/background")["tasks"]
        status = next((t["status"] for t in tasks if t["task_id"] == task_id), "gone")
        steps = _step_names(base, task_id)
        for name in steps[samples[-1][1] if samples else 0 :]:
            print(f"  {time.time() - started:5.1f}s  {status:9}  {name}")
        samples.append((status, len(steps)))
        if status not in RUNNING:
            return samples
        time.sleep(1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=7654)
    parser.add_argument("--wait", type=float, default=120, help="seconds to wait for a task")
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"

    print(f"Waiting up to {args.wait:.0f}s for a background task to start...")
    task = _next_task(base, args.wait)
    if task is None:
        print("No task started.")
        return 2
    print(f"Watching: {task['instruction'][:70]}")
    found = verdict(watch(base, task["task_id"]))
    if found == LIVE:
        print("PASS: steps came through while the task was running.")
        return 0
    if found == AT_THE_END:
        print("FAIL: steps only appeared when the task ended, so only a summary can be seen.")
        return 1
    print("Could not tell: that task took too few steps. Try one with several.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
