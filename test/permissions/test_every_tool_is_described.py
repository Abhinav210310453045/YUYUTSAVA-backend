"""Every tool this program has is one the gateway knows, and none escapes it by name.

A tool nobody described asks every time, which is safe but tiresome; one listed as
harmless that takes a path would not ask at all, which is worse. Both are caught
here, from the source, so a new tool cannot be forgotten.

Run:  .venv/bin/python -m pytest test/permissions/test_every_tool_is_described.py
"""

from __future__ import annotations

import ast
import unittest

from test.support.paths import PACKAGE
from yuyutsava.permissions.describe import DESCRIBERS, HARMLESS

#: Arguments that name a file, a command or an address.
_REACHES_OUT = {"path", "dest_path", "script_path", "command", "file_path", "directory", "url"}

#: Harmless although it has such an argument, each with why.
_EXPLAINED = {
    "ws_exa_get_contents": "the search service fetches the pages, not this computer",
}


def _tools() -> dict[str, set[str]]:
    """Every ``@tool`` function in the package, with its arguments."""
    found: dict[str, set[str]] = {}
    for file in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            decorators = {ast.unparse(d).split("(")[0] for d in node.decorator_list}
            if "tool" in decorators:
                found[node.name] = {a.arg for a in (*node.args.args, *node.args.kwonlyargs)}
    return found


class EveryToolIsDescribed(unittest.TestCase):
    def test_none_is_unknown(self) -> None:
        tools = _tools()
        self.assertGreater(len(tools), 40, "the tools were not found")
        unknown = sorted(set(tools) - set(DESCRIBERS) - set(HARMLESS))
        self.assertEqual(unknown, [], "add a describer in permissions/describe.py")

    def test_none_is_both(self) -> None:
        self.assertEqual(set(DESCRIBERS) & set(HARMLESS), set())

    def test_a_harmless_one_reaches_nothing(self) -> None:
        for name, args in _tools().items():
            if name in HARMLESS and name not in _EXPLAINED:
                self.assertEqual(args & _REACHES_OUT, set(), f"{name} needs a describer")


if __name__ == "__main__":
    unittest.main()
