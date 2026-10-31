"""The app's word for a tool is about a tool that exists.

`toolWords.json` is written by hand, and a tool renamed in the backend would
quietly lose its word, or its one-line summary would go blank because the
argument it reads is gone. Every entry is checked against the source, and every
native family has to resolve to a word.
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from yuyutsava.agents.task_runner.agent import TaskRunnerAgent
from yuyutsava.agents.task_runner.tools import bind_tools

ROOT = Path(__file__).resolve().parents[3]
WORDS = json.loads(
    (ROOT / "electron-app/src/renderer/conversations/toolWords.json").read_text(encoding="utf-8")
)
FAMILIES = "tr|ws|sk|ev|fo|db|mem|um|ctx|vis|artifact|todo"
# deepagents' own tools: replaced by tr_* for the model, still named in old chats.
BUILT_IN = {
    "read_file": {"file_path"},
    "write_file": {"file_path"},
    "edit_file": {"file_path"},
    "ls": {"path"},
    "grep": {"pattern"},
    "glob": {"pattern"},
    "execute": {"command"},
    "write_todos": {"todos"},
    "task": {"description"},
    "start_async_task": {"description"},
    "check_async_task": {"task_id"},
    "update_async_task": {"task_id"},
    "cancel_async_task": {"task_id"},
    "list_async_tasks": set(),
}


def _native_tools() -> dict[str, set[str]]:
    """Every native tool defined in the source, with its parameter names."""
    defined = re.compile(rf"def ((?:{FAMILIES})_[a-z_]+)\((.*?)\)\s*(?:->|:)", re.S)
    tools: dict[str, set[str]] = {}
    for path in (ROOT / "yuyutsava").rglob("*.py"):
        for name, params in defined.findall(path.read_text(encoding="utf-8")):
            found = set(re.findall(r"(?:^|,)\s*\*?([a-z_]+)\s*(?::|=|,|$)", params))
            tools.setdefault(name, set()).update(found)
    return tools


def _word_of(name: str) -> str | None:
    exact = WORDS["exact"].get(name)
    if exact:
        return exact[0]
    for prefix, word, *_ in WORDS["prefix"]:
        if name.startswith(prefix):
            return word
    return None


class ToolWordsMatchTheTools(unittest.TestCase):
    def setUp(self) -> None:
        self.tools = {**_native_tools(), **BUILT_IN}
        with tempfile.TemporaryDirectory() as tmp:
            bound = bind_tools(TaskRunnerAgent(Path(tmp).resolve()), agent_name="gp")
            self.tools.update({t.name: set(t.args) for t in bound})
        self.tools.setdefault("sk_search_skill", {"query"})

    def test_the_scan_sees_the_real_tools(self) -> None:
        for name in ("tr_read_file", "ws_tavily_search", "todo_add", "vis_chart", "mem_save"):
            self.assertIn(name, self.tools)

    def test_every_entry_is_a_real_tool(self) -> None:
        unknown = sorted(n for n in WORDS["exact"] if n not in self.tools)
        self.assertEqual(unknown, [])

    def test_every_entry_names_one_of_its_tools_parameters(self) -> None:
        wrong = {
            name: entry[1]
            for name, entry in WORDS["exact"].items()
            if len(entry) > 1 and entry[1] not in self.tools[name]
        }
        self.assertEqual(wrong, {})

    def test_every_native_tool_has_a_word(self) -> None:
        wordless = sorted(n for n in self.tools if _word_of(n) is None)
        self.assertEqual(wordless, [])

    def test_no_tool_name_can_pass_for_mcp(self) -> None:
        self.assertEqual(sorted(n for n in self.tools if "__" in n), [])


if __name__ == "__main__":
    unittest.main()
