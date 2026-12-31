"""The daemon's own questions reach a terminal chat, and are answered over its API.

The chat's background tasks are not among them: they run on a host of the chat's own, with
one watcher on it (`yuyutsava.cli.background`). Two watchers on one host both see the same
question, and the user was asked twice (`R-DRY-05`).
"""

from __future__ import annotations

import ast
import pathlib
import unittest
from unittest import mock

from yuyutsava.cli.background_approvals import BackgroundApprovals, loopback_url

_MODULE = "yuyutsava.cli.background_approvals"


class WhoAnswers(unittest.IsolatedAsyncioTestCase):
    async def test_without_a_daemon_there_is_nothing_to_answer(self) -> None:
        with mock.patch(f"{_MODULE}.read_daemon_discovery", return_value={}):
            self.assertIsNone((await BackgroundApprovals.open()).remote)

    async def test_a_running_daemon_is_followed(self) -> None:
        remote = mock.AsyncMock()
        with (
            mock.patch(
                f"{_MODULE}.read_daemon_discovery", return_value={"web_url": "http://0.0.0.0:7654"}
            ),
            mock.patch(f"{_MODULE}.CliRemoteHitl", return_value=remote),
        ):
            approvals = await BackgroundApprovals.open()
        remote.start.assert_awaited_once()
        remote.stop.side_effect = RuntimeError("no")
        await approvals.aclose()  # on the way out of a chat that worked

    async def test_closing_with_nothing_open_is_harmless(self) -> None:
        await BackgroundApprovals().aclose()


class TheDaemonUrlIsMadeLoopback(unittest.TestCase):
    """A daemon may advertise a wildcard bind with bearer auth enforced;
    connecting from 127.0.0.1 is exempt."""

    def test_wildcards_are_rewritten(self) -> None:
        self.assertEqual(loopback_url("http://0.0.0.0:7654"), "http://127.0.0.1:7654")
        self.assertEqual(loopback_url("http://[::]:7654"), "http://127.0.0.1:7654")

    def test_a_real_host_is_left_alone(self) -> None:
        self.assertEqual(loopback_url("http://192.168.1.5:7654"), "http://192.168.1.5:7654")


class OneWatcherPerHost(unittest.TestCase):
    ROOT = pathlib.Path(__file__).resolve().parent.parent.parent / "yuyutsava" / "cli"

    def test_only_the_chat_s_own_work_builds_one(self) -> None:
        offenders = []
        for path in sorted(self.ROOT.rglob("*.py")):
            if path.name == "background.py":
                continue
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                    if name == "AsyncTaskHealthWatcher":
                        offenders.append(f"{path.relative_to(self.ROOT.parent)}:{node.lineno}")
        self.assertEqual(offenders, [], f"watchers built outside the opener: {offenders}")


if __name__ == "__main__":
    unittest.main()
