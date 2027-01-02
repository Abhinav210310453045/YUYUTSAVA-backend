"""``yuyutsava permissions`` and ``/permissions``: one list, and taking things back.

Run:  .venv/bin/python -m pytest test/cli/test_permissions_command.py
"""

from __future__ import annotations

import contextlib
import io
import unittest

from test.support.permissions import PermissionCase
from yuyutsava.cli.commands.permissions import chat_permissions, run_permissions
from yuyutsava.cli.render.ansi_wrap import strip_ansi
from yuyutsava.permissions.overview import carried_over_notice
from yuyutsava.permissions.store import AccessStore


class PermissionsCommand(PermissionCase):
    def _run(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = run_permissions(["-w", str(self.project), *argv])
        return code, out.getvalue()

    def _allow(self, answer: str) -> str:
        self.person.answer = answer
        self.call("tr_read_file", path=str(self.secret))
        self.questions()
        path = (
            self.store.session_file("chat-1")
            if answer == "session"
            else self.store.project_file(str(self.project))
        )
        return self.store.access(path).rules[0].id

    def test_it_lists_and_takes_back(self) -> None:
        rule = self._allow("project")
        _, text = self._run()
        self.assertIn(f"May read files in {self.private}  {rule}", text)
        self.assertEqual(self._run("remove", rule)[0], 0)
        self.assertIn("Nothing is allowed beyond that", self._run()[1])
        code, text = self._run("remove", rule)
        self.assertEqual(code, 1)
        self.assertIn("no permission has the id", text)

    def test_other_chats_only_with_all(self) -> None:
        rule = self._allow("session")
        self.assertNotIn(rule, self._run()[1])
        self.assertIn(rule, self._run("--all")[1])

    def test_a_folder_can_be_opened_and_closed(self) -> None:
        self._run("folder", str(self.private))
        self.assertEqual(self.call("tr_read_file", path=str(self.secret))["status"], "success")
        self.call("tr_write_file", path=str(self.private / "x"), content="x")
        self.assertEqual(self.questions(), 1)
        self._run("folder", str(self.private), "--remove")
        self.call("tr_ls", path=str(self.private))
        self.assertEqual(self.questions(), 1)

    def test_in_a_chat_the_level_is_that_chats(self) -> None:
        chat_permissions(["level", "read_only"], self.project, "chat-1")
        listed = strip_ansi("\n".join(chat_permissions([], self.project, "chat-1")))
        self.assertIn("Level: read_only", listed)
        self.assertEqual(self.call("tr_write_file", path="a", content="x")["status"], "denied")
        answer = self.call("tr_write_file", path="a", content="x", chat="chat-2")
        self.assertEqual(answer["status"], "success")

    def test_an_older_users_notice_comes_once(self) -> None:
        home = self.root / "older"
        store = AccessStore(home / "access")
        self.assertEqual(carried_over_notice(store), "", "a new user has nothing to carry over")
        home.mkdir()
        (home / "state.db").touch()
        self.assertIn("not carried over", carried_over_notice(store))
        self.assertEqual(carried_over_notice(store), "")


if __name__ == "__main__":
    unittest.main()
