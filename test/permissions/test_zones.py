"""Which zone a path is in, by every name it has.

Run:  .venv/bin/python -m pytest test/permissions/test_zones.py
"""

from __future__ import annotations

import os
import sys
import unittest

from test.support.permissions import PermissionCase
from yuyutsava.permissions.facts import Do, Touch
from yuyutsava.permissions.rules import command_matches, host_matches, pattern_for
from yuyutsava.permissions.zones import Verdict, Zone, real_path

_MAC = sys.platform == "darwin"


class Zones(PermissionCase):
    def _place(self, path: str, do: Do = Do.READ) -> tuple[Zone, Verdict]:
        placed = self.gateway.zones().place(Touch(do, path, real_path(path)))
        return placed.zone, placed.verdict

    def test_the_table(self) -> None:
        home = os.path.expanduser("~")
        table = [
            (f"{self.project}/a", Zone.PROJECT, "allow allow ask"),
            (f"{self.project}/.yuyutsava/sandbox/a", Zone.SCRATCH, "allow allow allow"),
            (f"{self.project}/.yuyutsava/outputs/a", Zone.PROJECT, "allow allow ask"),
            (f"{self.private}/a", Zone.OUTSIDE, "ask ask ask"),
            (f"{home}/.ssh/id_ed25519", Zone.PRIVATE, "every every every"),
            (f"{self.project}/.env", Zone.PRIVATE, "every every every"),
            (f"{self.project}/deep/er/.env.local", Zone.PRIVATE, "every every every"),
            (f"{self.project}/.env.example", Zone.PROJECT, "allow allow ask"),
            (os.environ["YUYUTSAVA_HOME"] + "/settings.toml", Zone.OWN, "never never never"),
        ]
        words = {"allow": 0, "ask": 1, "every": 2, "never": 3}
        for path, zone, verdicts in table:
            for do, verdict in zip(Do, verdicts.split(), strict=True):
                with self.subTest(path, do=do.value):
                    self.assertEqual(self._place(path, do), (zone, Verdict(words[verdict])))

    def test_files_that_run_later(self) -> None:
        for name in (".git/hooks/pre-commit", ".vscode/tasks.json", ".envrc"):
            path = f"{self.project}/{name}"
            self.assertEqual(self._place(path)[1], Verdict.ALLOW, name)
            self.assertEqual(self._place(path, Do.CHANGE), (Zone.RUNS_LATER, Verdict.ASK), name)
        # Outside the project even reading it asks: the strictest answer counts.
        self.assertEqual(self._place(f"{self.private}/.git/config")[1], Verdict.ASK)

    def test_what_agents_work_in_under_our_folder_is_not_ours(self) -> None:
        card = os.environ["YUYUTSAVA_HOME"] + "/blobs/todoboard/card1/x"
        self.assertEqual(self._place(card)[0], Zone.OUTSIDE)

    @unittest.skipUnless(os.path.exists("/etc/hosts"), "a POSIX system folder")
    def test_system_folders_by_other_names(self) -> None:
        (self.project / "way").symlink_to("/etc")
        names = ["/etc/hosts", f"{self.project}/way/hosts", "/usr/bin/../../etc/hosts"]
        names += ["/ETC/hosts", "/System/Volumes/Data/private/etc/hosts"] if _MAC else []
        for path in names:
            self.assertEqual(self._place(path), (Zone.SYSTEM, Verdict.NEVER), path)

    @unittest.skipUnless(_MAC, "the Mac's second name for the disk")
    def test_the_macs_second_name_for_a_place(self) -> None:
        self.assertEqual(self._place(f"/System/Volumes/Data{self.project}/a")[0], Zone.PROJECT)
        self.assertEqual(real_path("/home/u/x"), "/home/u/x")


class CommandsAndHosts(unittest.TestCase):
    def test_a_pattern_is_only_for_plain_commands(self) -> None:
        for command, pattern in {
            "npm install left-pad": "npm install *",
            "pytest test/a.py": None,
            "git status": "git status *",
            "npm install && rm -rf x": None,
            "npm install $(cat x)": None,
            "python -c x": None,
            "python3.12 a.py": None,
            "sudo npm install": None,
            "bash -c ls": None,
            "rm -rf build": None,
            "FOO=1 npm install": None,
            "npm": None,
        }.items():
            self.assertEqual(pattern_for(command), pattern, command)

    def test_what_a_pattern_matches(self) -> None:
        for command, matches in {
            "npm install": True,
            "npm install a b": True,
            "npm installer": False,
            "npm install a; rm x": False,
            "npm install a\nrm x": False,
            "npm run install": False,
        }.items():
            self.assertEqual(command_matches("npm install *", command), matches, command)
        self.assertFalse(command_matches("bash *", "bash x"), "written by hand, still not one")
        self.assertTrue(command_matches("rm -rf build", "rm -rf build"))

    def test_hosts(self) -> None:
        self.assertTrue(host_matches("*.example.com", "a.example.com"))
        for host in ("example.com", "badexample.com", "example.com.evil.org"):
            self.assertFalse(host_matches("*.example.com", host), host)


if __name__ == "__main__":
    unittest.main()
