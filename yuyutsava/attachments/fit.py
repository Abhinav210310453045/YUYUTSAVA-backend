"""What a file is, and a copy of it small enough to send to a model.

The original is never changed. When it already fits, it is what is sent; otherwise a
smaller copy is written next to it:

* a picture is scaled to at most :data:`_IMAGE_SIDE` pixels and, if still heavy, saved
  as JPEG;
* a video becomes 480p at one picture a second with its sound, because one picture a
  second is what Google reads of a video;
* sound becomes a small mono MP3, which every model that hears accepts.

What a file is comes from its first bytes, never its name. That also keeps playlists
out: FFmpeg would follow one to other files or addresses.

Run as a program, in a process of its own: see :mod:`yuyutsava.attachments.child`.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

import av
from av.audio.resampler import AudioResampler
from av.filter import Graph
from PIL import Image, ImageOps

from yuyutsava.attachments.child import AttachmentError, Fitted
from yuyutsava.attachments.pdf import is_locked, page_count
from yuyutsava.llm.media import AUDIO, IMAGE, PDF, VIDEO
from yuyutsava.platform.pictures import convert_picture

_MB = 1_000_000

_IMAGE_SIDE = 2000
_IMAGE_BYTES = 3_500_000
#: Sent as they are, when small enough. Other formats are converted.
_IMAGE_MIMES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}

_VIDEO_AS_IS = 8 * _MB
_AUDIO_AS_IS = 5 * _MB
#: A shrunk recording aims under this, so it fits a request on every provider.
_TARGET_BYTES = 12 * _MB
_VIDEO_SIDE = 480

#: About what each kind costs, in tokens. All but the PDF's are what Google counted for
#: Gemini 4 Hydrogen and 3.8 Flash (2026-12-30: 1,120 a picture; 75 a second of video plus
#: 30 of its sound; 25 a second of sound), rounded up. A PDF page was 550 there, and
#: Claude reads each page as text and as a picture, so it is counted higher.
_IMAGE_TOKENS = 1_200
_PDF_PAGE_TOKENS = 1_000
_VIDEO_SECOND_TOKENS = 110
_AUDIO_SECOND_TOKENS = 32


#: Told how far along the work is, 0 to 1.
Report = Callable[[float], None]


_DAMAGED = "This file can't be opened. It may be damaged."

_FTYP_PICTURES = (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif")
#: How recordings start: Matroska and WebM, Ogg, FLAC, MP3 with tags, FLV, AIFF, AMR,
#: Windows Media, Core Audio, MPEG program streams.
_RECORDINGS = (
    b"\x1a\x45\xdf\xa3",
    b"OggS",
    b"fLaC",
    b"ID3",
    b"FLV\x01",
    b"FORM",
    b"#!AMR",
    b"\x30\x26\xb2\x75",
    b"caff",
    b"\x00\x00\x01\xba",
)


def _family(head: bytes) -> str:
    """``image``, ``pdf``, ``recording``, or ``""`` for anything else."""
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM", b"II*\x00", b"MM\x00*")):
        return IMAGE
    if head[:4] == b"RIFF":
        return IMAGE if head[8:12] == b"WEBP" else "recording"
    if head[4:8] == b"ftyp":
        return IMAGE if head[8:12] in _FTYP_PICTURES else "recording"
    if b"%PDF-" in head:
        return PDF
    # An MP3 or AAC stream without tags starts with eleven set bits.
    if head.startswith(_RECORDINGS) or (len(head) > 1 and head[0] == 0xFF and head[1] >= 0xE0):
        return "recording"
    return ""


def fit(source: Path, folder: Path, report: Report) -> Fitted:
    """Work out what *source* is and make the copy to send, in *folder* if one is needed."""
    try:
        with source.open("rb") as file:
            head = file.read(1024)
    except OSError as exc:
        raise AttachmentError("This file can't be read.") from exc
    if not head:
        raise AttachmentError("This file is empty.")
    family = _family(head)
    if family == IMAGE:
        return _fit_image(source, folder)
    if family == PDF:
        if is_locked(source):
            raise AttachmentError("This PDF is protected. Save a copy without a password first.")
        pages = page_count(source)
        return Fitted(PDF, source, "application/pdf", pages * _PDF_PAGE_TOKENS, pages=pages)
    if family:
        return _fit_recording(source, folder, report, head)
    raise AttachmentError("Only images, audio, video and PDFs can be attached.")


# ─── pictures ───────────────────────────────────────────────────────────────


def _open_image(source: Path, folder: Path) -> Image.Image:
    try:
        return _loaded(source)
    except Image.DecompressionBombError as exc:
        raise AttachmentError("This picture is too large to open. Make it smaller first.") from exc
    except (OSError, SyntaxError, ValueError) as exc:
        with tempfile.TemporaryDirectory(dir=folder) as room:
            copy = Path(room) / "converted.jpg"
            if convert_picture(source, copy):
                return _loaded(copy)
        raise AttachmentError(
            "This picture can't be opened. Save it as JPEG or PNG and attach that."
        ) from exc


def _loaded(path: Path) -> Image.Image:
    with Image.open(path) as image:
        image.load()
        return image


def _fit_image(source: Path, folder: Path) -> Fitted:
    image = _open_image(source, folder)
    mime = _IMAGE_MIMES.get(image.format or "")
    upright = ImageOps.exif_transpose(image)
    small = max(image.size) <= _IMAGE_SIDE and source.stat().st_size <= _IMAGE_BYTES
    turned = image.getexif().get(0x0112, 1) != 1
    if mime and small and not turned:
        return Fitted(IMAGE, source, mime, _IMAGE_TOKENS)
    upright.thumbnail((_IMAGE_SIDE, _IMAGE_SIDE), Image.Resampling.LANCZOS)
    see_through = upright.has_transparency_data
    copy = folder / "sent.png"
    if image.format != "JPEG":  # a photo as PNG would only grow
        upright.convert("RGBA" if see_through else "RGB").save(copy, optimize=True)
        if copy.stat().st_size <= _IMAGE_BYTES:
            return Fitted(IMAGE, copy, "image/png", _IMAGE_TOKENS)
        copy.unlink()
    copy = folder / "sent.jpg"
    if see_through:
        paper = Image.new("RGB", upright.size, "white")
        paper.paste(upright, mask=upright.convert("RGBA").getchannel("A"))
        upright = paper
    upright.convert("RGB").save(copy, quality=85, optimize=True)
    return Fitted(IMAGE, copy, "image/jpeg", _IMAGE_TOKENS)


# ─── recordings ─────────────────────────────────────────────────────────────


def _fit_recording(source: Path, folder: Path, report: Report, head: bytes) -> Fitted:
    try:
        with av.open(str(source)) as recording:
            pictures = [
                s for s in recording.streams.video if not s.disposition & s.disposition.attached_pic
            ]
            seconds = recording.duration / av.time_base if recording.duration else None
            container = recording.format.name
            if not pictures and not recording.streams.audio:
                raise AttachmentError(_DAMAGED)
        size = source.stat().st_size
        if pictures:
            mime = _video_mime(container, head)
            if mime and seconds and size <= _VIDEO_AS_IS:
                return _video(source, mime, seconds)
            copy = folder / "sent.mp4"
            return _video(copy, "video/mp4", _shrink_video(source, copy, seconds, report))
        mime = {"mp3": "audio/mpeg", "wav": "audio/wav"}.get(container)
        if mime and seconds and size <= _AUDIO_AS_IS:
            return _audio(source, mime, seconds)
        copy = folder / "sent.mp3"
        return _audio(copy, "audio/mpeg", _shrink_audio(source, copy, seconds, report))
    except (av.error.FFmpegError, ValueError, IndexError) as exc:
        raise AttachmentError(_DAMAGED) from exc


def _video(path: Path, mime: str, seconds: float) -> Fitted:
    return Fitted(VIDEO, path, mime, _tokens(seconds, _VIDEO_SECOND_TOKENS), seconds=seconds)


def _audio(path: Path, mime: str, seconds: float) -> Fitted:
    return Fitted(AUDIO, path, mime, _tokens(seconds, _AUDIO_SECOND_TOKENS), seconds=seconds)


def _tokens(seconds: float, each: int) -> int:
    return max(1, round(seconds)) * each


def _video_mime(container: str, head: bytes) -> str | None:
    if "webm" in container:
        return "video/webm" if b"webm" in head else None
    if "mp4" in container:
        return "video/quicktime" if head[8:12] == b"qt  " else "video/mp4"
    return None


def _bitrate(seconds: float | None, most: int, least: int) -> int:
    """Bits per second that keep a recording of *seconds* under the target size."""
    if not seconds:
        return most
    return int(min(most, max(least, _TARGET_BYTES * 8 * 0.9 / seconds)))


class _Pictures:
    """Turns a video's frames into one small, upright picture a second."""

    #: How to turn a frame upright, by the rotation it is stored with.
    _TURNS = {90: ["cclock"], -90: ["clock"], 270: ["clock"], 180: ["clock", "clock"]}

    def __init__(
        self,
        output: av.container.OutputContainer,
        stream: av.VideoStream,
        first: av.VideoFrame,
        bitrate: int,
    ) -> None:
        self._output = output
        self._turns = self._TURNS.get(first.rotation, [])
        wide, high = first.width, first.height
        if len(self._turns) == 1:
            wide, high = high, wide
        smaller = min(1.0, _VIDEO_SIDE / min(wide, high))
        self._size = tuple(max(2, int(side * smaller) // 2 * 2) for side in (wide, high))
        self._graph = self._build(stream)
        # Before anything is written: a file's streams are fixed once it has begun.
        self._out = output.add_stream("libx264", rate=1)
        self._out.width, self._out.height = self._size
        self._out.pix_fmt = "yuv420p"
        self._out.bit_rate = bitrate
        self._out.options = {"preset": "veryfast"}
        self._out.time_base = Fraction(1, 1)
        self._next = 0
        self.taken = 0

    def _build(self, stream: av.VideoStream) -> Graph:
        graph = Graph()
        steps = [graph.add_buffer(template=stream)]
        steps += [graph.add("transpose", way) for way in self._turns]
        steps += [graph.add("scale", "{}:{}".format(*self._size)), graph.add("format", "yuv420p")]
        steps.append(graph.add("buffersink"))
        graph.link_nodes(*steps).configure()
        return graph

    def take(self, frame: av.VideoFrame) -> None:
        """Write *frame* if a second has passed since the last one written."""
        at = max(frame.time or 0.0, 0.0)
        if at < self._next:
            return
        self._graph.push(frame)
        picture = self._graph.pull()
        second = int(at)
        picture.pts, picture.time_base = second, Fraction(1, 1)
        picture.pict_type = 0
        self._output.mux(self._out.encode(picture))
        self._next = second + 1
        self.taken += 1

    def finish(self) -> None:
        self._output.mux(self._out.encode(None))


class _Sound:
    """Turns a recording's sound into a small mono track."""

    def __init__(
        self, output: av.container.OutputContainer, codec: str, bitrate: int, hertz: int
    ) -> None:
        self._output = output
        self._out = output.add_stream(codec, rate=hertz, layout="mono")
        self._out.bit_rate = bitrate
        self._resampler = AudioResampler(
            format=self._out.codec_context.format,
            layout="mono",
            rate=hertz,
        )
        self.samples = 0
        self._hertz = hertz

    @property
    def seconds(self) -> float:
        return self.samples / self._hertz

    def take(self, frame: av.AudioFrame) -> None:
        self._write(self._resampler.resample(frame))

    def finish(self) -> None:
        if self.samples:
            self._write(self._resampler.resample(None))
        self._output.mux(self._out.encode(None))

    def _write(self, pieces: list[av.AudioFrame]) -> None:
        for piece in pieces:
            piece.pts, piece.time_base = self.samples, Fraction(1, self._hertz)
            self.samples += piece.samples
            self._output.mux(self._out.encode(piece))


def _progress(at: float | None, seconds: float | None) -> float:
    return min(0.99, at / seconds) if at and seconds else 0.0


def _first_frame(source: Path) -> av.VideoFrame:
    with av.open(str(source)) as recording:
        for frame in recording.decode(video=0):
            return frame
    raise AttachmentError(_DAMAGED)


def _shrink_video(source: Path, copy: Path, seconds: float | None, report: Report) -> float:
    """Write *source* to *copy* small; how long it turned out to be."""
    end = 0.0
    total = _bitrate(seconds, most=350_000, least=32_000)
    voice = 32_000 if total > 100_000 else 16_000
    first = _first_frame(source)
    with av.open(str(source)) as recording, av.open(str(copy), "w", format="mp4") as output:
        video = recording.streams.video[0]
        video.thread_type = "AUTO"
        heard = recording.streams.audio[:1]
        pictures = _Pictures(output, video, first, total - voice)
        sound = _Sound(output, "aac", voice, 16_000) if heard else None
        for packet in recording.demux(video, *heard):
            for frame in _decoded(packet):
                end = max(end, frame.time or 0.0)
                if isinstance(frame, av.VideoFrame):
                    pictures.take(frame)
                elif sound is not None:
                    sound.take(frame)
            report(_progress(end, seconds))
        if not pictures.taken:
            raise AttachmentError(_DAMAGED)
        pictures.finish()
        if sound is not None:
            sound.finish()
    return seconds or end


def _decoded(packet: av.Packet) -> list[av.VideoFrame | av.AudioFrame]:
    """*packet*'s frames; none for a damaged one, as the rest is still worth having."""
    try:
        return packet.decode()
    except av.error.InvalidDataError:
        return []


def _shrink_audio(source: Path, copy: Path, seconds: float | None, report: Report) -> float:
    with av.open(str(source)) as recording, av.open(str(copy), "w", format="mp3") as output:
        sound = _Sound(output, "libmp3lame", _bitrate(seconds, 48_000, 16_000), 24_000)
        for packet in recording.demux(recording.streams.audio[0]):
            for frame in _decoded(packet):
                sound.take(frame)
            report(_progress(sound.seconds, seconds))
        if not sound.samples:
            raise AttachmentError(_DAMAGED)
        sound.finish()
    return sound.seconds


def _say(message: dict) -> None:
    sys.stdout.write(f"{json.dumps(message)}\n")
    sys.stdout.flush()


def main(source: str, folder: str) -> None:
    """Fit one file, telling the parent process about it as JSON lines."""
    told = 0.0

    def report(at: float) -> None:
        nonlocal told
        if time.monotonic() - told > 0.2:
            told = time.monotonic()
            _say({"at": round(at, 3)})

    try:
        fitted = fit(Path(source), Path(folder), report)
    except AttachmentError as exc:
        _say({"problem": str(exc)})
        return
    _say({"fitted": {**asdict(fitted), "sent": str(fitted.sent)}})


if __name__ == "__main__":
    main(*sys.argv[1:3])


__all__ = ["Report", "fit", "main"]
