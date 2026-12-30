"""One loader, one order, for the terminal and the daemon.

There were two. Setup saved to ``~/.yuyutsava/.env``, the daemon read it and the
terminal did not, so a search key given to setup was never used in a chat. The
daemon let that file beat the shell. And a daemon that restarted itself took the
values it had loaded before for the shell's, so a changed ``settings.toml`` was
ignored.
"""

from __future__ import annotations

import os
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from yuyutsava.config import env_file, settings_file
from yuyutsava.config.settings_file import LOADED, SettingsStore, load_settings, loaded_names

KEY = "TAVILY_API_KEY"

#: Strongest first.
ORDER = ("shell", "settings", "home", "checkout")


class _Home(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.checkout = Path(tmp.name) / "checkout"
        self.home.mkdir()
        self.checkout.mkdir()
        os_environ = {"YUYUTSAVA_HOME": str(self.home), "PYTHON_DOTENV_DISABLED": ""}
        for patch in (
            mock.patch.dict(os.environ, os_environ),
            mock.patch.object(env_file, "checkout_root", return_value=self.checkout),
            mock.patch.object(
                env_file, "find_dotenv", side_effect=lambda **_: str(self.checkout / ".env")
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.environ: dict[str, str] = {}

    def put(self, where: str, value: str) -> None:
        if where == "shell":
            self.environ[KEY] = value
        elif where == "settings":
            SettingsStore(self.home / "settings.toml").set({KEY: value})
        else:
            folder = self.home if where == "home" else self.checkout
            (folder / ".env").write_text(f"{KEY}={value}\n", encoding="utf-8")


class TheOrder(_Home):
    def test_every_combination_of_places(self) -> None:
        for present in product((True, False), repeat=len(ORDER)):
            places = [place for place, here in zip(ORDER, present, strict=True) if here]
            with self.subTest(places=places):
                self.setUp()
                for place in places:
                    self.put(place, place)
                load_settings(self.environ)
                self.assertEqual(self.environ.get(KEY), places[0] if places else None)

    def test_a_key_blanked_in_the_shell_stays_blank(self) -> None:
        self.put("settings", "a key")
        self.environ[KEY] = ""
        load_settings(self.environ)
        self.assertEqual(self.environ[KEY], "", "`TAVILY_API_KEY= yuyutsava` goes without it")

    def test_a_broken_settings_file_does_not_stop_a_start(self) -> None:
        self.put("home", "home")
        (self.home / "settings.toml").write_text("[search\n", encoding="utf-8")
        with self.assertLogs("yuyutsava.config.settings_file", "WARNING"):
            load_settings(self.environ)
        self.assertEqual(self.environ[KEY], "home")


class LoadingAgain(_Home):
    """A daemon that restarts itself, and a chat right after setup."""

    def test_a_change_and_a_removal_are_both_picked_up(self) -> None:
        self.put("settings", "old")
        load_settings(self.environ)
        self.put("settings", "new")
        load_settings(self.environ)
        self.assertEqual(self.environ[KEY], "new")
        SettingsStore(self.home / "settings.toml").unset([KEY])
        load_settings(self.environ)
        self.assertNotIn(KEY, self.environ)
        self.assertNotIn(LOADED, self.environ)

    def test_what_a_child_process_was_given_on_purpose_wins(self) -> None:
        self.put("settings", "file")
        load_settings(self.environ)
        child = {**self.environ, KEY: "one-off"}
        load_settings(child)
        self.assertEqual(child[KEY], "one-off")

    def test_the_mark_never_holds_the_value(self) -> None:
        self.put("settings", "tvly-secret")
        load_settings(self.environ)
        self.assertEqual(loaded_names(self.environ), {KEY})
        self.assertNotIn("tvly-secret", self.environ[LOADED])


class AnInstalledCopy(_Home):
    def setUp(self) -> None:
        super().setUp()
        env_file.checkout_root.return_value = None

    def test_it_reads_only_its_own_home(self) -> None:
        self.put("checkout", "someone else's .env")
        load_settings(self.environ)
        self.assertNotIn(KEY, self.environ)
        env_file.find_dotenv.assert_not_called()

    def test_it_is_not_offered_a_file_inside_the_package(self) -> None:
        self.assertEqual([c.path for c in env_file.choices()], [self.home / ".env"])


class BothPrograms(unittest.TestCase):
    def test_the_terminal_and_the_daemon_use_this_loader_and_no_other(self) -> None:
        from yuyutsava.cli import cli
        from yuyutsava.daemon import main as daemon

        for program in (cli, daemon):
            with self.subTest(program.__name__):
                self.assertIs(program.load_settings, settings_file.load_settings)
                self.assertFalse(hasattr(program, "load_dotenv"))


if __name__ == "__main__":
    unittest.main()
