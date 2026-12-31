"""``yuyutsava`` on a Python it was not written for: it gets one that fits, once."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import venv
from pathlib import Path
from unittest import mock

from test.support.paths import REPO
from yuyutsava import launch

WINDOWS = os.name == "nt"


class WhatItNeeds(unittest.TestCase):
    def on(self, *version: int) -> mock._patch:
        return mock.patch.object(sys, "version_info", version)

    def test_a_python_that_fits_needs_nothing(self) -> None:
        for minor in range(launch.OLDEST[1], launch.NEWEST[1] + 1):
            with self.subTest(minor), self.on(3, minor, 0):
                self.assertIsNone(launch.need(("visuals",)))

    def test_too_old_and_too_new_name_both_and_ask_for_the_range(self) -> None:
        for minor in (9, 10, 15, 16):
            with self.subTest(minor), self.on(3, minor, 0):
                wanted = launch.need(())
                self.assertEqual(
                    wanted.reason, f"You have Python 3.{minor}. YUYUTSAVA needs 3.11 to 3.14"
                )
                self.assertEqual(wanted.python, ">=3.11,<3.15")

    def test_voice_gets_the_one_it_works_on(self) -> None:
        with self.on(3, 13, 0):
            self.assertEqual(launch.need(("visuals", "voice")).python, "3.11")
        with self.on(3, 11, 9):
            self.assertIsNone(launch.need(("voice",)))

    def test_one_without_sqlite_gets_one_that_uv_brings(self) -> None:
        with mock.patch.object(launch, "sqlite_problem", return_value="this came without SQLite"):
            wanted = launch.need(())
        self.assertTrue(wanted.managed)
        self.assertTrue(wanted.reason.startswith("This came without SQLite"))


class ReadByOldPythons(unittest.TestCase):
    def test_nothing_in_it_is_newer_than_3_9(self) -> None:
        for path in (REPO / "yuyutsava" / f"{n}.py" for n in ("launch", "installed", "__init__")):
            ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 9))

    def test_it_loads_the_standard_library_and_nothing_of_ours(self) -> None:
        code = (
            "import sys; from yuyutsava import launch; launch.need(()); "
            "print(sorted(m for m in sys.modules if m.startswith('yuyutsava')))"
        )
        done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True)
        self.assertEqual(
            done.stdout.decode().strip(), "['yuyutsava', 'yuyutsava.installed', 'yuyutsava.launch']"
        )


class WithAHome(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        patch = mock.patch.object(launch, "home", return_value=self.home)
        patch.start()
        self.addCleanup(patch.stop)

    def made(self, name: str, prefix: str = sys.prefix) -> Path:
        folder = self.home / name
        folder.mkdir()
        (folder / "yuyutsava.json").write_text(json.dumps({"prefix": prefix}))
        return folder


class TheOldOnes(WithAHome):
    """One folder per version; the last one goes when nothing runs from it."""

    def test_those_of_this_install_go_and_those_of_another_stay(self) -> None:
        keep, old = self.made("2"), self.made("1")
        other = self.made("other", prefix=str(REPO))
        lost = self.made("lost", prefix=str(self.home / "an install that was removed"))
        (self.home / "never finished").mkdir()
        launch.remove_others(keep)
        self.assertEqual({p for p in self.home.iterdir() if p.is_dir()}, {keep, other})
        self.assertFalse(old.exists() or lost.exists())

    def test_one_that_is_running_keeps_every_file_until_it_ends(self) -> None:
        folder = self.made("1")
        venv.create(folder, with_pip=False, symlinks=not WINDOWS)
        python = folder / ("Scripts/python.exe" if WINDOWS else "bin/python")
        code = f"""
            import sys; sys.path.insert(0, {str(REPO)!r})
            from yuyutsava import launch
            launch._mark_in_use(); print("up", flush=True); sys.stdin.read()
        """
        running = subprocess.Popen(
            [str(python), "-c", textwrap.dedent(code)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        with running:
            self.assertEqual(running.stdout.readline().strip(), b"up")
            launch.remove_others(None)
            self.assertTrue((folder / "yuyutsava.json").exists(), "deleted under a program")
            self.assertTrue(python.exists())
            running.stdin.close()
        launch.remove_others(None)
        self.assertEqual([p.name for p in self.home.iterdir() if p.is_dir()], [])


class GettingIt(WithAHome):
    def setUp(self) -> None:
        super().setUp()
        self.wanted = launch.Need("You have Python 3.15. YUYUTSAVA needs 3.11 to 3.14", ">=3.11")
        for name, value in (("_version", "9.9.9"), ("_package", "yuyutsava==9.9.9")):
            patch = mock.patch.object(launch, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.said: list[str] = []
        patch = mock.patch.object(launch, "_say", side_effect=lambda t, end="": self.said.append(t))
        patch.start()
        self.addCleanup(patch.stop)

    def uv(self, code: str) -> mock._patch:
        """A pretend uv: this Python running *code*, with uv's arguments after it."""
        real = subprocess.Popen

        def start(command: list[str], **how: object) -> subprocess.Popen:
            return real([sys.executable, "-c", code, *command[1:]], **how)

        stack = mock.patch.multiple(launch, _uv=lambda: "uv")
        stack.start()
        self.addCleanup(stack.stop)
        return mock.patch.object(launch.subprocess, "Popen", start)

    WORKS = "import sys, pathlib; a = sys.argv; a[1] == 'venv' and pathlib.Path(a[-1]).mkdir()"

    def test_it_is_made_once(self) -> None:
        with self.uv(self.WORKS):
            first = launch.environment(self.wanted, ())
            self.assertEqual(launch.note(first)["version"], "9.9.9")
            before = len(self.said)
            self.assertEqual(launch.environment(self.wanted, ()), first)
        self.assertEqual(len(self.said), before, "it was made again")

    def test_one_that_was_never_finished_is_made_again(self) -> None:
        with self.uv("import sys; print('no internet'); sys.exit(sys.argv[1] == 'pip')"):
            with self.assertRaisesRegex(launch.NotReady, "no internet"):
                launch.environment(self.wanted, ())
        (self.home / "9.9.9").mkdir(exist_ok=True)
        (self.home / "9.9.9" / "half").touch()
        with self.uv(self.WORKS):
            folder = launch.environment(self.wanted, ())
        self.assertFalse((folder / "half").exists())

    def test_other_features_are_another_environment(self) -> None:
        plain, voice = (launch._folder(self.wanted, e) for e in ((), ("voice",)))
        self.assertNotEqual(plain, voice)
        self.assertEqual(voice, launch._folder(self.wanted, ("voice",)))


class HandingOver(unittest.TestCase):
    """Windows cannot replace a program by another: the launcher has to stand by."""

    CHILD = """
        import ctypes, sys, time
        try:
            if sys.argv[1] == "ctrl-c":
                ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0)  # to everyone here
                time.sleep(20)
        except KeyboardInterrupt:
            sys.exit(7)
        sys.exit(5)
    """

    def start(self, how: str, **options: int) -> int:
        code = f"""
            import sys; sys.path.insert(0, {str(REPO)!r})
            from yuyutsava import launch
            launch._bin = lambda folder, program: sys.executable
            sys.argv = ["yuyutsava", "-c", {textwrap.dedent(self.CHILD)!r}, {how!r}]
            sys.exit(launch._hand_over(None))
        """
        return subprocess.run(
            [sys.executable, "-c", textwrap.dedent(code)], timeout=60, **options
        ).returncode

    def test_the_exit_code_comes_through(self) -> None:
        self.assertEqual(self.start("plain"), 5)

    @unittest.skipUnless(WINDOWS, "elsewhere the launcher is gone by then")
    def test_ctrl_c_is_for_yuyutsava_to_handle(self) -> None:
        self.assertEqual(self.start("ctrl-c", creationflags=subprocess.CREATE_NEW_CONSOLE), 7)


if __name__ == "__main__":
    unittest.main()
