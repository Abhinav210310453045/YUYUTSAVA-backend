"""The app sends exactly the answers the daemon knows about a model that failed.

The prompt's answers are ``llm.desk.Do``; the app's buttons send them by name
(``conversations/modelTrouble.js``). A name only one side knows is a button that does
nothing. The JS is read as text: the list is a plain literal by design.

Run:  .venv/bin/python -m pytest test/daemon/web/test_model_trouble_ui_contract.py
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from yuyutsava.llm.desk import Do

RENDERER = Path(__file__).resolve().parents[3] / "electron-app/src/renderer"
JS = RENDERER / "conversations/modelTrouble.js"
CARD = RENDERER / "components/asks/ModelTroubleCard.jsx"


class TheAppAndTheDaemonAgree(unittest.TestCase):
    def test_on_what_can_be_answered(self) -> None:
        listed = re.search(r"ANSWERS\s*=\s*Object\.freeze\(\[([^\]]*)\]\)", JS.read_text())
        self.assertIsNotNone(listed, "modelTrouble.js no longer declares ANSWERS")
        self.assertEqual(set(re.findall(r"'([^']+)'", listed.group(1))), {do.value for do in Do})

    def test_every_answer_has_a_button(self) -> None:
        sent = set(re.findall(r"onAnswer\(trouble, '(\w+)'", CARD.read_text()))
        self.assertEqual(sent, {do.value for do in Do})


if __name__ == "__main__":
    unittest.main()
