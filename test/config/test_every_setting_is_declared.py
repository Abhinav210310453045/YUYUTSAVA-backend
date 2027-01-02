"""Every variable the code reads can be set by command, or says why not.

51 variables were read by the code and missing from the catalog, so
``yuyutsava config set`` refused them as unknown. Someone who installed YUYUTSAVA
has no ``.env`` and no source to find them in.

A name counts when it is read through ``os.environ`` or ``config.env``, or is any
``YUYUTSAVA_*`` string in the code. Model variables are ``models.toml``'s business.
"""

from __future__ import annotations

import ast
import re
import unittest

from test.support.paths import REPO
from yuyutsava.config.catalog import INTERNAL, known_keys
from yuyutsava.llm.settings import KEY_VARIABLES, SETTING_VARIABLES, SHARED_VARIABLES

#: Other programs' variables, which YUYUTSAVA only looks at.
OTHERS = {
    "AWS_CONFIG_FILE",
    "AWS_SHARED_CREDENTIALS_FILE",
    "CLOUDSDK_CONFIG",
    "COLORFGBG",
    "COLORTERM",
    "DISPLAY",
    "EDITOR",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GRPC_VERBOSITY",
    "LANGFUSE_OTEL_TRACES_EXPORT_PATH",
    "LANGGRAPH_NO_VERSION_CHECK",
    "LOCALAPPDATA",
    "PYTHON_DOTENV_DISABLED",
    "ProgramData",
    "ProgramFiles",
    "ProgramFiles(x86)",
    "SystemRoot",
    "TERM",
    "VISUAL",
    "WAYLAND_DISPLAY",
}

_READERS = {"env", "env_flag", "env_int", "env_float", "getenv"}
_OURS = re.compile(r"YUYUTSAVA_[A-Z0-9_]+")


def _is_environ_get(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in _READERS
    return isinstance(func, ast.Attribute) and (
        func.attr in _READERS or (func.attr == "get" and "environ" in ast.unparse(func.value))
    )


def variables_read() -> dict[str, str]:
    """``{variable: a file that reads it}``."""
    found: dict[str, str] = {}
    for path in sorted((REPO / "yuyutsava").rglob("*.py")):
        if path.name == "catalog.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _OURS.fullmatch(node.value):
                    found.setdefault(node.value, path.name)
            elif isinstance(node, ast.Call) and node.args and _is_environ_get(node):
                name = node.args[0]
                if isinstance(name, ast.Constant) and isinstance(name.value, str):
                    found.setdefault(name.value, path.name)
    return found


class EverySettingIsDeclared(unittest.TestCase):
    def test_nothing_is_read_that_nobody_can_find(self) -> None:
        models = {*KEY_VARIABLES, *SETTING_VARIABLES, *SHARED_VARIABLES}
        declared = {*known_keys(), *INTERNAL, *OTHERS, *models}
        missing = {name: where for name, where in variables_read().items() if name not in declared}
        self.assertEqual(missing, {}, "add it to config/catalog.py, or to INTERNAL with a reason")

    def test_internal_ones_are_not_settings_too_and_still_exist(self) -> None:
        self.assertEqual(set(INTERNAL) & set(known_keys()), set())
        self.assertEqual(set(INTERNAL) - set(variables_read()), set(), "nothing reads these now")

    def test_each_internal_one_says_why(self) -> None:
        for name, reason in INTERNAL.items():
            with self.subTest(name):
                self.assertGreater(len(reason.split()), 3)


if __name__ == "__main__":
    unittest.main()
