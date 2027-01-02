"""A file dragged onto a terminal arrives as text, escaped or quoted by the terminal."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from yuyutsava.platform.dropped import split_dropped


class DroppedFiles(unittest.TestCase):
    def setUp(self) -> None:
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        self.room = Path(room.name).resolve()
        self.shot = self.file("Screenshot at 4.05\u202fPM (1).png")
        self.plain = self.file("a.png")

    def file(self, name: str) -> Path:
        path = self.room / name
        path.write_bytes(b"x")
        return path

    def test_each_way_a_terminal_writes_a_path(self) -> None:
        for text in (f"'{self.shot}'", f'"{self.shot}"', self.shot.as_uri()):
            with self.subTest(text):
                self.assertEqual(split_dropped(text), ([self.shot], ""))

    @unittest.skipIf(os.name == "nt", "there a backslash separates folders")
    def test_a_path_with_its_spaces_escaped(self) -> None:
        escaped = str(self.shot).replace(" ", r"\ ").replace("(", r"\(").replace(")", r"\)")
        self.assertEqual(split_dropped(escaped), ([self.shot], ""))

    def test_the_words_around_it_are_kept(self) -> None:
        line = f"what's in {self.plain}, isn't it odd"
        self.assertEqual(split_dropped(line), ([self.plain], "what's in  isn't it odd"))

    def test_several_keep_their_order(self) -> None:
        other = self.file("b.png")
        paths, rest = split_dropped(f"{other} {self.plain}")
        self.assertEqual((paths, rest), ([other, self.plain], ""))

    def test_a_word_or_a_missing_file_is_only_text(self) -> None:
        for line in (
            "a.png is broken",
            f"{self.room}/gone.png",
            "/model hydrogen",
            "either/or",
            "'",
        ):
            with self.subTest(line):
                self.assertEqual(split_dropped(line), ([], line))

    def test_windows_keeps_its_backslashes(self) -> None:
        # Read by the rules for Windows; the file is this system's.
        paths, _ = split_dropped(f'"{self.shot}"', windows=True)
        self.assertEqual(paths, [self.shot])


if __name__ == "__main__":
    unittest.main()
