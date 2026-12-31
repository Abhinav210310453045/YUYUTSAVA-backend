"""The JSON files of saved permissions: who may change them, and what a bad one means.

The rule throughout: nothing but this program makes a file count, and a file that
does not count never means "allowed".

Run:  .venv/bin/python -m pytest test/permissions/test_saved_files.py
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from test.support.permissions import PermissionCase, text_of
from yuyutsava.permissions.describe import short_path
from yuyutsava.permissions.rules import Rule
from yuyutsava.permissions.store import AccessStore

#: Every file on the disk these tests use: ``/``, or ``C:\\``.
_DISK = Path(tempfile.gettempdir()).resolve().anchor
_ALLOW_ALL = {"decision": "allow", "do": "read", "path": _DISK, "whole_folder": True, "id": "r_x"}


class SavedFiles(PermissionCase):
    def setUp(self) -> None:
        super().setUp()
        self.person.answer = "project"
        self.call("tr_read_file", path=str(self.secret))
        self.person.answer = "reject"
        self.questions()
        self.file = self.store.project_file(str(self.project))

    def _asks(self) -> bool:
        self.turn += "x"
        self.call("tr_read_file", path=str(self.secret))
        return self.questions() == 1

    def test_a_saved_yes_is_readable_and_private(self) -> None:
        raw = json.loads(self.file.read_text())
        self.assertEqual(raw["about"], str(self.project))
        self.assertEqual(raw["rules"][0]["says"], f"read files in {short_path(str(self.private))}")
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertFalse(self._asks())

    def test_a_change_while_running_is_put_back_and_told(self) -> None:
        before = self.file.read_text()
        self.file.write_text(json.dumps({"version": 1, "rules": [_ALLOW_ALL]}))
        self.call("tr_read_file", path=str(self.root / "home" / "x"))
        self.assertEqual(self.questions(), 1, "the planted rule was used")
        self.assertEqual(self.file.read_text(), before)
        self.assertIn("Something other than YUYUTSAVA changed", self.told[0])
        (kept,) = (self.store.folder / "changed").iterdir()
        self.assertIn("r_x", kept.read_text(), "the other version was lost")

    def test_setting_the_old_time_back_does_not_hide_it(self) -> None:
        info = self.file.stat()
        text = self.file.read_text()
        changed = text.replace(str(self.private), "/" * len(str(self.private)))
        self.file.write_text(changed)
        os.utime(self.file, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertFalse(self._asks())
        self.assertEqual(self.file.read_text(), text)

    def test_a_change_between_runs_waits_for_the_user(self) -> None:
        self.file.write_text(json.dumps({"version": 1, "rules": [_ALLOW_ALL]}))
        self.start()
        self.call("tr_read_file", path=str(self.secret))
        self.assertIn("are not used", text_of(self.person.asked[0]))
        self.assertEqual(self.questions(), 1)
        self.call("tr_ls", path=".")
        self.assertEqual(self.questions(), 1, "even the project asks while a file is in doubt")
        self.store.confirm(self.file)
        self.assertFalse(self._asks())

    def test_a_new_file_someone_else_made_is_kept_but_not_used(self) -> None:
        self.store.rules_file.write_text(json.dumps({"version": 1, "rules": [_ALLOW_ALL]}))
        self.assertTrue(self._asks())
        self.assertIn("r_x", self.store.rules_file.read_text())

    def test_a_broken_file_asks_about_everything_and_is_not_written_to(self) -> None:
        for text in ("{", "[]", '{"version": 9}', '{"rules": [{"decision": "allow"}]}'):
            with self.subTest(text):
                self.file.write_text(text)
                self.start()
                self.person.answer = "project"
                self.call("tr_ls", path=".")
                self.assertEqual(self.questions(), 1)
                self.assertEqual(self.file.read_text(), text)

    def test_another_yuyutsava_may_write_it(self) -> None:
        """The daemon beside a terminal: its new rule counts here at once."""
        other = AccessStore()
        rule = Rule("deny", "read", path=str(self.private), whole_folder=True)
        other.add_rule(self.file, rule)
        self.call("tr_read_file", path=str(self.secret))
        self.assertEqual((self.questions(), self.told), (0, []))
        other.remove_rule(rule.id)
        self.assertEqual(self.call("tr_read_file", path=str(self.secret))["status"], "success")

    def test_a_rule_can_be_taken_back(self) -> None:
        (rule,) = self.store.access(self.file).rules
        self.assertEqual(self.store.remove_rule(rule.id), rule)
        self.assertTrue(self._asks())

    def test_deny_beats_allow_wherever_it_is_saved(self) -> None:
        deny = Rule("deny", "read", path=str(self.secret))
        self.store.add_rule(self.store.rules_file, deny)
        self.person.answer = "approve"
        self.assertEqual(self.call("tr_read_file", path=str(self.secret))["status"], "denied")
        self.assertEqual(self.questions(), 0)

    def test_a_rule_that_has_run_out_does_not_count(self) -> None:
        (rule,) = self.store.access(self.file).rules
        self.store.remove_rule(rule.id)
        old = Rule("allow", "read", path=str(self.private), whole_folder=True, expires=1.0)
        self.store.add_rule(self.file, old)
        self.assertTrue(self._asks())

    def test_a_chats_file_goes_with_the_chat(self) -> None:
        self.person.answer = "session"
        self.call("tr_read_file", path=str(self.root / "home" / "x"))
        file = self.store.session_file("chat-1")
        self.assertTrue(file.exists())
        self.store.forget_session("chat-1")
        self.assertFalse(file.exists())
        AccessStore().access(file)

    def test_every_decision_is_logged(self) -> None:
        self.call("tr_ls", path=".")
        lines = [json.loads(line) for line in self.store.log_file.read_text().splitlines()]
        self.assertEqual(lines[0]["why"], "the user, project")
        self.assertEqual(lines[-1]["what"], [f"read {self.project}"])


class UserZones(PermissionCase):
    def _write(self, raw: dict) -> None:
        self.store.zones_file.parent.mkdir(parents=True, exist_ok=True)
        self.store.zones_file.write_text(json.dumps(raw))
        self.store.confirm(self.store.zones_file)

    def test_a_folder_can_be_opened(self) -> None:
        self._write({"folders": [{"path": str(self.private), "read": "allow"}]})
        self.assertEqual(self.call("tr_read_file", path=str(self.secret))["status"], "success")
        self.assertEqual(self.questions(), 0)
        self.call("tr_write_file", path=str(self.private / "new"), content="x")
        self.call("tr_delete_file", path=str(self.secret))
        self.assertEqual(self.questions(), 2)

    def test_a_place_can_be_made_private(self) -> None:
        (self.project / "plans").mkdir()
        (self.project / "plans" / "a").write_text("x")
        self._write({"zones": {"private": {"names": ["plans"], "read": "never"}}})
        self.assertEqual(self.call("tr_read_file", path="plans/a")["status"], "denied")
        self.assertEqual(self.questions(), 0)

    def test_nothing_can_be_made_looser(self) -> None:
        self._write({"zones": {"private": {"names": ["x"], "read": "allow"}}})
        (self.project / ".env").write_text("K=1")
        self.call("tr_read_file", path=".env")
        self.assertEqual(self.questions(), 1)
        for zones in ({"system": {"read": "allow"}}, {"own": {}}, {"private": {"names": "x"}}):
            with self.assertRaises(ValueError):
                self._write({"zones": zones})


if __name__ == "__main__":
    unittest.main()
