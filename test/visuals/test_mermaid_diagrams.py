"""A Mermaid diagram needs no service: its source is saved, and the app draws it.

Nothing here may reach the network. `requests.post` is the only way out this
package has (`_kroki.py`), so each test runs with it refusing.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from yuyutsava.todoboard.artifacts import resolve_block
from yuyutsava.todoboard.errors import TodoValidationError
from yuyutsava.visuals.events import image_event_from_result
from yuyutsava.visuals.render import render
from yuyutsava.visuals.store_unified import sqlite_visual_store
from yuyutsava.visuals.tools import make_visual_tools
from yuyutsava.visuals.types import MERMAID_MIME, VisualError

SOURCE = "flowchart TD\n  A[Start] --> B[नमस्ते]"


class _NoNetwork(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        refused = requests.ConnectionError("refused")
        patcher = mock.patch.object(requests, "post", side_effect=refused)
        self.post = patcher.start()
        self.addCleanup(patcher.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


class WhatIsSaved(_NoNetwork):
    def test_it_is_the_source_and_nothing_is_sent(self) -> None:
        for language in ("mermaid", "Mermaid", "mmd", "flowchart"):
            with self.subTest(language=language):
                made = render("diagram", {"language": language, "source": SOURCE})
                self.assertEqual(made.mime, MERMAID_MIME)
                self.assertEqual(made.image_bytes.decode("utf-8"), SOURCE)
        self.post.assert_not_called()

    def test_a_code_fence_around_it_is_dropped(self) -> None:
        for fence in ("```mermaid\n{}\n```", "```\n{}\n```\n", "\n```mermaid\n{}```"):
            with self.subTest(fence=fence):
                spec = {"language": "mermaid", "source": fence.format(SOURCE)}
                self.assertEqual(render("diagram", spec).image_bytes.decode("utf-8"), SOURCE)

    def test_nothing_to_draw_is_refused(self) -> None:
        for source in ("", None, "  \n", "```mermaid\n\n```"):
            with self.subTest(source=source), self.assertRaises(VisualError):
                render("diagram", {"language": "mermaid", "source": source})

    def test_a_language_that_needs_a_service_points_at_mermaid(self) -> None:
        with self.assertRaises(VisualError) as caught:
            render("diagram", {"language": "d2", "source": "a -> b"})
        self.assertIn("Mermaid", str(caught.exception))
        self.assertNotIn("docker", str(caught.exception).lower())


class WhatTheToolAnswers(_NoNetwork):
    async def asyncSetUp(self) -> None:
        store = sqlite_visual_store(self.folder / "state.db")
        self.tools = {t.name: t for t in make_visual_tools(store, output_dir=self.folder)}

    async def test_the_app_is_told_what_kind_of_file_it_is(self) -> None:
        """Without it the app takes the source for a PNG and shows a broken image."""
        body = await self.tools["vis_diagram"].ainvoke({"language": "mermaid", "source": SOURCE})
        event = image_event_from_result(body)
        self.assertEqual(event["mime"], MERMAID_MIME)
        self.assertEqual(Path(event["path"]).suffix, ".mmd")
        self.assertEqual(Path(event["path"]).read_text(encoding="utf-8"), SOURCE)

    async def test_showing_it_again_says_the_same(self) -> None:
        first = await self.tools["vis_diagram"].ainvoke({"language": "mermaid", "source": SOURCE})
        visual_id = json.loads(first)["visual_id"]
        again = await self.tools["vis_show_artifact"].ainvoke({"visual_id": visual_id})
        self.assertEqual(json.loads(again), json.loads(first))


class OnATodo(_NoNetwork):
    def test_making_one_there_keeps_the_source(self) -> None:
        block = resolve_block("diagram")
        path, mime = block.generate({"language": "mermaid", "source": SOURCE}, self.folder)
        self.assertEqual((path.suffix, mime), (".mmd", MERMAID_MIME))

    def test_a_saved_one_can_be_attached_by_its_path(self) -> None:
        file = self.folder / "vis_1.mmd"
        file.write_text(SOURCE, encoding="utf-8")
        self.assertEqual(resolve_block("diagram").validate(path=str(file)), MERMAID_MIME)

    def test_a_document_is_still_not_a_diagram(self) -> None:
        file = self.folder / "notes.txt"
        file.write_text("words", encoding="utf-8")
        with self.assertRaises(TodoValidationError):
            resolve_block("diagram").validate(path=str(file))


if __name__ == "__main__":
    unittest.main()
