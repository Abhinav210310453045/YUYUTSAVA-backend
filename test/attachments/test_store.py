"""One copy per file: who keeps it, and when it goes.

Real files through the real shrinking process, made here with Pillow and PyAV.
"""

from __future__ import annotations

import os
import struct
import tempfile
import threading
import time
import unittest
import wave
import zlib
from pathlib import Path

import av
import numpy as np
from PIL import Image

from yuyutsava.attachments.child import AttachmentError
from yuyutsava.attachments.pdf import page_count
from yuyutsava.attachments.store import AttachmentStore, safe_filename


def write_video(path: Path, *, side: int = 64, seconds: int = 2, noisy: bool = False) -> Path:
    rng = np.random.default_rng(0)
    with av.open(str(path), "w", format="mp4") as out:
        stream = out.add_stream("libx264", rate=10)
        stream.width, stream.height, stream.pix_fmt = side * 2, side, "yuv420p"
        stream.options = {"preset": "ultrafast", "crf": "1" if noisy else "30"}
        for n in range(seconds * 10):
            shape = (side, side * 2, 3)
            colour = rng.integers(0, 255, shape) if noisy else np.full(shape, n * 5)
            frame = av.VideoFrame.from_ndarray(colour.astype(np.uint8), format="rgb24")
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    return path


def write_wav(path: Path, seconds: int) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(48_000)
        out.writeframes(np.random.default_rng(0).bytes(48_000 * 4 * seconds))
    return path


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        self.room = Path(room.name)
        self.store = AttachmentStore(self.room / "store")

    def picture(self, name: str = "a.png", size: tuple[int, int] = (30, 20)) -> Path:
        path = self.room / name
        Image.new("RGB", size, "red").save(path)
        return path

    def upload(self, source: Path, name: str | None = None):
        path = self.store.incoming()
        path.write_bytes(source.read_bytes())
        return self.store.prepare(self.store.add(path, name or source.name).id)

    def folders(self) -> int:
        return sum(1 for f in self.store.root.iterdir() if not f.name.startswith("."))


class MakingAFileFit(StoreCase):
    def test_a_small_picture_is_sent_as_it_is(self) -> None:
        file = self.upload(self.picture())
        self.assertEqual((file.state, file.kind, file.sent), ("ready", "image", file.path))

    def test_a_huge_picture_is_scaled_and_the_original_kept(self) -> None:
        file = self.upload(self.picture(size=(5000, 2500)))
        self.assertEqual(Image.open(file.sent).size, (2000, 1000))
        self.assertEqual(Image.open(file.path).size, (5000, 2500))

    def test_a_turned_photo_is_sent_upright(self) -> None:
        path, exif = self.room / "p.jpg", Image.Exif()
        exif[0x0112] = 6
        Image.new("RGB", (40, 20)).save(path, exif=exif)
        self.assertEqual(Image.open(self.upload(path).sent).size, (20, 40))

    def test_a_heavy_video_becomes_one_picture_a_second(self) -> None:
        source = write_video(self.room / "v.mp4", side=720, seconds=3, noisy=True)
        file = self.upload(source)
        self.assertGreater(file.size, 8_000_000)
        self.assertLess(file.sent_size, file.size / 10)
        with av.open(file.sent) as sent:
            stream = sent.streams.video[0]
            self.assertEqual((stream.width, stream.height, stream.frames), (960, 480, 3))
        self.assertEqual((round(file.seconds), file.tokens), (3, 330))

    def test_long_audio_becomes_a_small_mp3(self) -> None:
        file = self.upload(write_wav(self.room / "a.wav", 40))
        self.assertEqual((file.kind, file.mime), ("audio", "audio/mpeg"))
        self.assertLess(file.sent_size, 300_000)
        self.assertEqual(round(file.seconds), 40)

    def test_what_cannot_be_used_says_why(self) -> None:
        cut = write_video(self.room / "v.mp4").read_bytes()[:700]
        for name, data, why in (
            ("notes.txt", b"hello", "Only images, audio, video and PDFs"),
            ("empty.png", b"", "empty"),
            ("cut.mp4", cut, "damaged"),
            ("bad.png", b"\x89PNG\r\n\x1a\n" + b"x" * 50, "can't be opened"),
            ("list.mp4", b"#EXTM3U\n/etc/hosts\n", "Only images"),
            ("locked.pdf", b"%PDF-1.7\n/Type /Pages /Count 1\n/Encrypt 5 0 R", "protected"),
        ):
            with self.subTest(name):
                (self.room / name).write_bytes(data)
                file = self.upload(self.room / name)
                self.assertEqual(file.state, "failed")
                self.assertIn(why, file.problem)

    def test_pdf_pages_are_counted_plain_and_packed(self) -> None:
        tree = b"<< /Type /Pages /Kids [3 0 R] /Count 12 >>"
        packed = zlib.compress(tree)
        plain = self.room / "plain.pdf"
        plain.write_bytes(b"%PDF-1.4\n" + tree)
        newer = self.room / "newer.pdf"
        newer.write_bytes(b"%PDF-1.7\n<< /Type /ObjStm /N 1 >>\nstream\n" + packed + b"\nendstream")
        self.assertEqual((page_count(plain), page_count(newer)), (12, 12))

    def test_a_picture_too_large_to_open_is_refused(self) -> None:
        def chunk(tag: bytes, data: bytes) -> bytes:
            crc = struct.pack(">I", zlib.crc32(tag + data))
            return struct.pack(">I", len(data)) + tag + data + crc

        header = struct.pack(">IIBBBBB", 60_000, 60_000, 8, 2, 0, 0, 0)
        path = self.room / "bomb.png"
        body = chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"0")) + chunk(b"IEND", b"")
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + body)
        self.assertIn("too large", self.upload(path).problem)


class OneCopy(StoreCase):
    def test_the_same_file_twice_is_stored_once(self) -> None:
        source = self.picture()
        first, second = self.upload(source), self.upload(source, "other name.png")
        self.assertEqual(first.id, second.id)
        self.assertEqual(self.folders(), 1)

    def test_it_goes_with_the_last_chat_that_used_it(self) -> None:
        file = self.upload(self.picture())
        self.store.send("chat-1", [file.id])
        self.store.send("todo:card:2", [file.id])
        self.assertEqual(self.store.release("chat-1"), 0)
        self.assertEqual(self.store.release("todo:card:2"), 1)
        self.assertEqual(self.folders(), 0)

    def test_removing_it_from_one_text_box_leaves_the_other(self) -> None:
        source = self.picture()
        file = self.upload(source)
        self.upload(source)
        self.store.remove(file.id)
        self.assertEqual(self.folders(), 1)
        self.store.remove(file.id)
        self.assertEqual(self.folders(), 0)

    def test_removing_a_file_stops_its_work(self) -> None:
        source = write_video(self.room / "v.mp4", side=720, seconds=20, noisy=True)
        path = self.store.incoming()
        os.replace(source, path)
        file = self.store.add(path, "v.mp4")
        threading.Timer(0.5, self.store.remove, [file.id]).start()
        began = time.monotonic()
        with self.assertRaises(KeyError):
            self.store.prepare(file.id)
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self.folders(), 0)

    def test_the_sweep_takes_only_what_nobody_sent(self) -> None:
        sent, unsent = (
            self.upload(self.picture("a.png")),
            self.upload(self.picture("b.png", (9, 9))),
        )
        self.store.send("chat", [sent.id])
        self.assertEqual(self.store.sweep(), 0)
        self.assertEqual(self.store.sweep(time.time() + 25 * 3600), 1)
        self.assertEqual(self.store.get(sent.id).id, sent.id)
        with self.assertRaises(KeyError):
            self.store.get(unsent.id)

    def test_a_made_up_id_names_no_file(self) -> None:
        for bad in ("../../etc", "", "g" * 32):
            with self.assertRaises(KeyError):
                self.store.get(bad)

    def test_file_names_are_made_safe(self) -> None:
        self.assertEqual(safe_filename("../../a b?.png"), "a b_.png")
        self.assertEqual(safe_filename("C:\\x\\y.png"), "y.png")
        self.assertEqual(safe_filename(""), "file")


class WhatTheAgentOpens(StoreCase):
    def test_it_is_read_where_it_is_and_not_copied(self) -> None:
        source = self.picture()
        file = self.store.look_at(source, thread_id="chat")
        self.assertEqual((file.path, file.sent), (str(source), str(source)))
        self.assertEqual(self.store.sweep(time.time() + 8 * 24 * 3600), 1)

    def test_a_file_that_moved_is_found_again(self) -> None:
        self.store.look_at(self.picture(), thread_id="chat")
        moved = (self.room / "a.png").rename(self.room / "b.png")
        self.assertEqual(self.store.look_at(moved, thread_id="chat").sent, str(moved))

    def test_attaching_it_later_keeps_a_copy(self) -> None:
        source = self.picture()
        self.store.look_at(source, thread_id="chat")
        file = self.upload(source)
        source.unlink()
        self.assertTrue(Path(file.sent).is_file())

    def test_what_cannot_be_opened_is_an_error(self) -> None:
        (self.room / "a.txt").write_text("hello")
        with self.assertRaises(AttachmentError):
            self.store.look_at(self.room / "a.txt", thread_id="chat")

    def test_only_the_chat_it_was_given_to_may_open_it_unasked(self) -> None:
        file = self.upload(self.picture())
        self.store.send("mine", [file.id])
        self.assertTrue(self.store.given_to("mine", Path(file.path)))
        self.assertFalse(self.store.given_to("other", Path(file.path)))
        self.assertFalse(self.store.given_to("mine", self.room / "a.png"))


if __name__ == "__main__":
    unittest.main()
