"""The table: what counts as a pass, how sure it is, and what it warns about."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from compare import cost, read_trial, report, score, without_broken


class CompareCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.job = Path(folder.name)
        self.made = 0

    def _trial(
        self,
        task: str,
        reward: float | None,
        *,
        agent: str = "mine",
        error: str | None = None,
        said: str = "",
        **used: Any,
    ):
        self.made += 1
        folder = self.job / f"{task}__{self.made}"
        (folder / "agent").mkdir(parents=True)
        (folder / "agent" / "steps.txt").write_text(said)
        result = {
            "agent_info": {"name": agent},
            "task_name": task,
            "agent_result": used or None,
            "verifier_result": None if reward is None else {"rewards": {"reward": reward}},
            "exception_info": error and {"exception_type": error},
            "agent_execution": {
                "started_at": "2026-12-31T00:00:00Z",
                "finished_at": "2026-12-31T00:01:30Z",
            },
        }
        (folder / "result.json").write_text(json.dumps(result))
        return read_trial(folder / "result.json")

    def test_only_a_finished_run_that_passes_its_tests_counts(self) -> None:
        self.assertTrue(self._trial("a", 1.0).passed)
        self.assertFalse(self._trial("a", 0.0).passed)
        self.assertFalse(self._trial("a", None).passed)
        self.assertFalse(self._trial("a", 1.0, error="AgentTimeoutError").passed)

    def test_more_tries_at_the_same_tasks_do_not_shrink_the_margin(self) -> None:
        once = [self._trial(task, reward) for task, reward in (("a", 1.0), ("b", 0.0))]
        self.assertEqual(score(once), score(once * 3))
        passed, margin = score(once)
        self.assertEqual(passed, 50)
        self.assertAlmostEqual(margin, 98, places=0)
        self.assertIsNone(score(once[:1])[1])

    def test_cached_input_has_its_own_price(self) -> None:
        self.assertAlmostEqual(cost((1_000_000, 400_000, 100_000), (1.0, 0.1, 5.0)), 1.14)

    def test_failures_to_run_are_shown_and_a_missing_count_is_not_a_zero(self) -> None:
        trials = [
            self._trial("a", 1.0, n_input_tokens=1000, n_output_tokens=100),
            self._trial("b", 0.0, error="AgentTimeoutError"),
            self._trial("c", None, error="RuntimeError"),
        ]
        table = report(trials, None)
        self.assertRegex(table, r"\| mine \| 33\.3% ± [\d.]+ \| 3 \| 3 \| 1 \| 1 \| 1,100 \|")
        self.assertIn("2 run(s) left no token count", table)
        self.assertIn("RuntimeError in", table)

    def test_a_small_gap_is_a_tie(self) -> None:
        def trials(agent: str, passes: int):
            return [self._trial(f"t{n}", float(n < passes), agent=agent) for n in range(50)]

        self.assertIn("a tie", report(trials("mine", 30) + trials("other", 28), None))
        self.assertIn(
            "mine is ahead by 6.0 points", report(trials("mine", 30) + trials("other", 27), None)
        )

    def test_a_task_nobody_can_pass_is_left_out(self) -> None:
        official = [
            self._trial("fine", 1.0, agent="oracle"),
            self._trial("flaky", 0.0, agent="oracle"),
            self._trial("flaky", 1.0, agent="oracle"),
            self._trial("broken", 0.0, agent="oracle"),
        ]
        mine = [self._trial(task, 0.0) for task in ("fine", "flaky", "broken", "untested")]
        kept, broken = without_broken(mine, official)
        self.assertEqual([t.task for t in kept], ["fine", "flaky", "untested"])
        self.assertEqual(broken, ["broken"])

    def test_it_says_when_a_comparison_is_unfair(self) -> None:
        trials = [self._trial("a", 1.0), self._trial("b", 1.0, agent="other")]
        self.assertIn("did not run the same tasks", report(trials, None))
        looked = self._trial("a", 1.0, said="curl https://www.tbench.ai/registry")
        self.assertIn("LOOK AT THIS RUN", report([looked], None))


if __name__ == "__main__":
    unittest.main()
