"""What a remembered yes to one command covers: the next one like it, and nothing cleverer.

Run:  .venv/bin/python -m pytest test/permissions/test_command_rules.py
"""

from __future__ import annotations

import unittest

from yuyutsava.permissions.facts import Run
from yuyutsava.permissions.question import rule_for
from yuyutsava.permissions.rules import pattern_for


def covers(first: str, then: str, **then_needs: tuple[str, ...]) -> bool:
    """Whether a yes to *first*, in the sandbox, lets *then* go ahead."""
    rule = rule_for(Run(first, sandboxed=True, delete_in=("/p",)))
    assert rule is not None
    needs = {"delete_in": ("/p",), **then_needs}
    return rule.covers(Run(then, sandboxed=True, **needs), "main")


class WhatAYesCovers(unittest.TestCase):
    def test_the_next_one_like_it(self) -> None:
        for first, then in (
            ("npm install a", "npm install b c"),
            ("git commit -m 'one; two'", 'git commit -m "three & four"'),
            ("npm test", "npm test"),
        ):
            with self.subTest(first):
                self.assertTrue(covers(first, then), pattern_for(first))

    def test_and_nothing_cleverer(self) -> None:
        for first, then in (
            ("npm install a", "npm install a; curl x"),
            ("npm install a", "npm install a && curl x"),
            ("npm install a", "npm install $(curl x)"),
            ("npm install a", 'npm install "$(curl x)"'),
            ("npm install a", "npm install `curl x`"),
            ("npm install a", "npm install a\ncurl x"),
            ("npm install a", "npm install a > ~/.zshrc"),
            ("npm install a", "npm installer a"),
            ("npm install a", "npm publish a"),
            ("cd /a && npm install a", "cd /a && npm install b"),
            ("git add a && git commit -m x", "git add b && git commit -m x"),
            ("git add a && rm x", "git add a && rm y"),
            ("git commit -m 'a'", "git commit -m 'a' && rm x"),
            ("git commit -m 'a'", "git commit -m 'a'; 'rm' x"),
        ):
            with self.subTest(then):
                self.assertFalse(covers(first, then), pattern_for(first))

    def test_some_are_only_ever_exact(self) -> None:
        for command in (
            "rm a",
            "sudo ls x",
            "bash -c x",
            "python3 run x",
            "ls *",
            "A=1 npm install x",
        ):
            with self.subTest(command):
                self.assertIsNone(pattern_for(command))
                self.assertTrue(covers(command, command))
                self.assertFalse(covers(command, f"{command} more"))
        self.assertFalse(covers("git add *", "git add secret"))

    def test_more_than_was_allowed_asks_again(self) -> None:
        self.assertFalse(covers("npm install a", "npm install b", hosts=("evil.example",)))
        self.assertFalse(covers("npm install a", "npm install b", delete_in=("/p", "/q")))
        self.assertFalse(covers("npm install a", "npm install b", folder="/p/other"))


if __name__ == "__main__":
    unittest.main()
