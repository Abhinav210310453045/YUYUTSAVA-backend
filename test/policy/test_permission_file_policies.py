"""What ``permissions.json`` still does: daily limits. What it no longer does: allow.

Run:  .venv/bin/python -m pytest test/policy/test_permission_file_policies.py
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from yuyutsava.policy.builtin.tool_permissions import load_daily_caps


class DailyCaps(unittest.TestCase):
    def _load(self, listed: object) -> dict[str, int]:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "permissions.json"
            path.write_text(json.dumps({"tool_categories": listed}))
            return load_daily_caps(path)

    def test_limits_are_read_in_order(self) -> None:
        caps = self._load({"ws_exa_*": {"daily_cap": 2}, "ws_*": {"daily_cap": "5"}})
        self.assertEqual(list(caps.items()), [("ws_exa_*", 2), ("ws_*", 5)])

    def test_auto_approve_allows_nothing_and_says_so(self) -> None:
        with self.assertLogs("yuyutsava.policy.builtin.tool_permissions", "WARNING") as logs:
            self.assertEqual(self._load({"tr_*": {"policy": "auto_approve"}}), {})
        self.assertIn("no longer used", logs.output[0])

    def test_a_bad_entry_is_skipped(self) -> None:
        with self.assertLogs("yuyutsava.policy.builtin.tool_permissions", "WARNING"):
            caps = self._load({"a": 1, "b": {"daily_cap": "x"}, "c": {"daily_cap": 3}})
        self.assertEqual(caps, {"c": 3})

    def test_no_file_is_no_limit(self) -> None:
        self.assertEqual(load_daily_caps(Path("/nonexistent/permissions.json")), {})


if __name__ == "__main__":
    unittest.main()
