"""One table from Harbor's results.

    python evals/compare.py evals/jobs/yuyutsava evals/jobs/deepagents
    python evals/compare.py evals/jobs/yuyutsava --official evals/jobs/official
    python evals/compare.py evals/jobs/yuyutsava --price 0.10 0.01 0.40

A run that crashed or ran out of time has failed, whatever it left behind. Those are
counted in the score and shown again on their own.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import combinations
from pathlib import Path
from typing import Any

#: A smaller gap than this can come from how a benchmark is set up, not from the agent.
TIE = 5.0

#: The benchmark's own pages, where the answers are.
ANSWERS = re.compile(
    r"tbench\.ai|github\.com/(?:harbor-framework|laude-institute)/terminal-bench", re.I
)


@dataclass(frozen=True)
class Trial:
    """One agent's one try at one task."""

    agent: str
    task: str
    passed: bool
    error: str | None
    seconds: float | None
    tokens: tuple[int, int, int] | None  # input, of which cached, output
    saw_answers: bool
    folder: Path


def read_trial(result: Path) -> Trial:
    data = json.loads(result.read_text())
    error = (data.get("exception_info") or {}).get("exception_type")
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    used = data.get("agent_result") or {}
    counts = [used.get(f"n_{kind}_tokens") for kind in ("input", "cache", "output")]
    return Trial(
        agent=data["agent_info"]["name"],
        task=data["task_name"],
        passed=error is None and rewards.get("reward", 0) >= 1,
        error=error,
        seconds=_seconds(data.get("agent_execution") or {}),
        tokens=(counts[0], counts[1] or 0, counts[2] or 0) if counts[0] else None,
        saw_answers=_saw_answers(result.parent / "agent"),
        folder=result.parent,
    )


def _seconds(timing: dict[str, Any]) -> float | None:
    if not timing.get("started_at") or not timing.get("finished_at"):
        return None
    start, end = (datetime.fromisoformat(timing[k]) for k in ("started_at", "finished_at"))
    return (end - start).total_seconds()


def _saw_answers(logs: Path) -> bool:
    texts = (p for p in logs.rglob("*") if p.suffix in {".txt", ".json", ".log", ".jsonl"})
    return any(ANSWERS.search(p.read_text(errors="replace")) for p in texts)


def score(trials: Iterable[Trial]) -> tuple[float, float | None]:
    """The percentage passed and its 95% margin, which one task cannot have.

    The margin comes from how much the tasks differ. Tries at one task are alike, so
    counting each as new evidence would make it look smaller than it is.
    """
    by_task: dict[str, list[bool]] = defaultdict(list)
    for trial in trials:
        by_task[trial.task].append(trial.passed)
    rates = [100 * statistics.mean(tries) for tries in by_task.values()]
    if len(rates) < 2:
        return statistics.mean(rates), None
    return statistics.mean(rates), 1.96 * statistics.stdev(rates) / len(rates) ** 0.5


def cost(tokens: tuple[int, int, int], price: tuple[float, float, float]) -> float:
    """Dollars, for *price* in dollars per million: input, cached input, output."""
    sent, cached, written = tokens
    return ((sent - cached) * price[0] + cached * price[1] + written * price[2]) / 1e6


def _mean(values: list[float], form: str) -> str:
    return form.format(statistics.mean(values)) if values else "not known"


def report(trials: list[Trial], price: tuple[float, float, float] | None) -> str:
    agents: dict[str, list[Trial]] = defaultdict(list)
    for trial in trials:
        agents[trial.agent].append(trial)
    head = ["Agent", "Score", "Tasks", "Runs", "Timed out", "Crashed", "Tokens", "Cost", "Time"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, runs in agents.items():
        passed, margin = score(runs)
        late = sum(t.error == "AgentTimeoutError" for t in runs)
        known = [t.tokens for t in runs if t.tokens]
        row = [
            name,
            f"{passed:.1f}%" + ("" if margin is None else f" ± {margin:.1f}"),
            str(len({t.task for t in runs})),
            str(len(runs)),
            str(late),
            str(sum(t.error is not None for t in runs) - late),
            _mean([t[0] + t[2] for t in known], "{:,.0f}"),
            _mean([cost(t, price) for t in known] if price else [], "${:.3f}"),
            _mean([t.seconds for t in runs if t.seconds is not None], "{:.0f} s"),
        ]
        lines.append("| " + " | ".join(row) + " |")
    lines += ["", "Tokens, cost and time are the average for one run.", ""]
    lines += _notes(agents)
    return "\n".join(lines)


def _notes(agents: dict[str, list[Trial]]) -> list[str]:
    notes = []
    for (one, its), (other, theirs) in combinations(agents.items(), 2):
        gap = score(its)[0] - score(theirs)[0]
        ahead = one if gap > 0 else other
        said = "a tie" if abs(gap) < TIE else f"{ahead} is ahead by {abs(gap):.1f} points"
        notes.append(f"- {one} and {other}: {said}.")
        if {t.task for t in its} != {t.task for t in theirs}:
            notes.append("  They did not run the same tasks, so this is not a fair comparison.")
    for name, runs in agents.items():
        uncounted = sum(t.tokens is None for t in runs)
        if uncounted:
            notes.append(
                f"- {name}: {uncounted} run(s) left no token count. They are not averaged."
            )
        notes += [f"- {name}: {t.error} in {t.folder}" for t in runs if t.error]
        notes += [
            f"- {name}: LOOK AT THIS RUN, it mentions the benchmark's own pages: {t.folder}"
            for t in runs
            if t.saw_answers
        ]
    return notes


def without_broken(trials: list[Trial], official: list[Trial]) -> tuple[list[Trial], list[str]]:
    """*trials* less the tasks the official solution never passed, and those tasks.

    A task can break by itself, when a server its tests need is gone. Nobody can pass it
    then, so it says nothing about an agent.
    """
    passed = {t.task for t in official if t.passed}
    broken = sorted({t.task for t in official} - passed)
    return [t for t in trials if t.task not in broken], broken


def read_jobs(folders: list[Path]) -> list[Trial]:
    return [read_trial(r) for job in folders for r in sorted(job.glob("*/result.json"))]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("jobs", nargs="+", type=Path, help="Harbor's folder for each job")
    parser.add_argument(
        "--price",
        nargs=3,
        type=float,
        metavar=("INPUT", "CACHED", "OUTPUT"),
        help="the model's price in dollars per million tokens",
    )
    parser.add_argument(
        "--official",
        type=Path,
        help="the job that ran the official solutions; tasks they fail are left out",
    )
    args = parser.parse_args()
    trials, broken = read_jobs(args.jobs), []
    if args.official:
        trials, broken = without_broken(trials, read_jobs([args.official]))
    if not trials:
        parser.error("no results in there")
    print(report(trials, tuple(args.price) if args.price else None))
    if broken:
        print(f"\nLeft out, because the official solution fails too: {', '.join(broken)}.")


if __name__ == "__main__":
    main()
