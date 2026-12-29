"""Files on a terminal message: what each line attaches, sends, holds back and says."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from yuyutsava.cli.attach import TerminalFiles
from yuyutsava.storage.models import ModelChoice

ALL = frozenset({"image", "pdf", "audio", "video"})


class _Models:
    """Two models: ``sees`` takes images only, the default takes everything."""

    def target(self, task: str) -> SimpleNamespace:
        return SimpleNamespace(model="gemini", type="vertex", family="gemini", kinds=ALL)

    def resolve(self, reference: str) -> SimpleNamespace:
        return SimpleNamespace(
            model=reference, type="anthropic", family="anthropic", kinds=frozenset({"image"})
        )

    def media(self, target: SimpleNamespace) -> frozenset[str]:
        return target.kinds

    def window(self, target: SimpleNamespace) -> int:
        return 100_000


class _Sessions:
    def __init__(self) -> None:
        self.models = ModelChoice()

    async def get(self, session_id: str) -> SimpleNamespace:
        return SimpleNamespace(models=self.models)


class TerminalMessages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        self.room = Path(room.name).resolve()
        patch = mock.patch.dict("os.environ", {"YUYUTSAVA_BLOBS_DIR": str(self.room / "blobs")})
        patch.start()
        self.addCleanup(patch.stop)
        self.said: list[str] = []
        self.sessions = _Sessions()
        session = SimpleNamespace(id="s", thread_id="cli-1")
        self.files = TerminalFiles(lambda: session, _Models(), self.sessions, tell=self.said.append)
        self.photo = self.picture("my photo.png")
        self.pdf = self.room / "paper.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\n<< /Type /Pages /Count 1 >>")

    def picture(self, name: str, colour: str = "red") -> Path:
        path = self.room / name
        Image.new("RGB", (20, 20), colour).save(path)
        return path

    def stored(self) -> int:
        root = self.room / "blobs" / "attachments"
        return sum(1 for f in root.iterdir() if not f.name.startswith("."))

    async def test_a_line_without_files_is_not_its_business(self) -> None:
        for line in ("hello", "", "/model"):
            self.assertIsNone(await self.files.take(line))

    async def test_a_path_with_words_goes_at_once(self) -> None:
        line = f"what is in '{self.photo}'"
        out = await self.files.take(line)
        self.assertTrue(out.ready)
        self.assertEqual((out.text, [f.name for f in out.files]), (line, ["my photo.png"]))
        self.assertIn("Attached my photo.png", self.said[0])

    async def test_a_path_alone_waits_for_the_message(self) -> None:
        self.assertFalse((await self.files.take(f"'{self.photo}'")).ready)
        self.assertIsNone(await self.files.take("/usage"), "commands still work meanwhile")
        out = await self.files.take("what is it")
        self.assertEqual((out.text, len(out.files)), ("what is it", 1))
        self.assertIsNone(await self.files.take("and now"), "it goes once")

    async def test_enter_sends_it_without_words(self) -> None:
        await self.files.take(f"'{self.photo}'")
        out = await self.files.take("")
        self.assertEqual((out.ready, out.text, len(out.files)), (True, "", 1))

    async def test_one_the_model_cannot_take_is_named_and_enter_sends_without_it(self) -> None:
        self.sessions.models = ModelChoice(model="sees")
        line = f"compare '{self.photo}' and {self.pdf}"
        self.assertFalse((await self.files.take(line)).ready)
        said = "\n".join(self.said)
        self.assertIn("paper.pdf is not attached. sees can't take PDFs.", said)
        self.assertIn("Enter to send without it", said)
        out = await self.files.take("")
        self.assertEqual((out.text, [f.kind for f in out.files]), (line, ["image"]))
        self.assertEqual(self.stored(), 1)

    async def test_a_model_changed_since_is_asked_again(self) -> None:
        await self.files.take(str(self.pdf))
        self.sessions.models = ModelChoice(model="sees")
        self.assertFalse((await self.files.take("sum it up")).ready)
        out = await self.files.take("")
        self.assertEqual((out.text, out.files), ("sum it up", ()))

    async def test_the_limit_of_images_holds_here_too(self) -> None:
        names = " ".join(str(self.picture(f"{n}.png", f"#0000{n:02}")) for n in range(21))
        await self.files.take(names)
        self.assertIn("20.png is not attached. That is over the limit of 20 images.", self.said[-2])
        self.assertEqual(len((await self.files.take("")).files), 20)

    async def test_detach_takes_them_off_and_deletes_the_copies(self) -> None:
        await self.files.take(f"'{self.photo}'")
        self.assertFalse((await self.files.take("/detach")).ready)
        self.assertEqual(self.stored(), 0)
        self.assertIsNone(await self.files.take("hello"))

    async def test_what_is_on_the_clipboard(self) -> None:
        picture = Image.new("RGB", (9, 9), "blue")
        for found, said in (
            (picture, "Attached Pasted image.png"),
            ([str(self.photo)], "Attached my photo.png"),
            (None, "There is no image on the clipboard"),
        ):
            with mock.patch("yuyutsava.cli.attach.ImageGrab.grabclipboard", return_value=found):
                self.files.paste()
                await asyncio.sleep(0)
                await self.files.take("/usage")
            self.assertIn(said, self.said[-1])
        self.assertEqual(len((await self.files.take("both")).files), 2)

    async def test_linux_without_a_clipboard_tool_says_which(self) -> None:
        with mock.patch(
            "yuyutsava.cli.attach.ImageGrab.grabclipboard", side_effect=NotImplementedError
        ):
            self.files.paste()
            await self.files.take("/usage")
        self.assertIn("install wl-clipboard or xclip", self.said[-1])


if __name__ == "__main__":
    unittest.main()
