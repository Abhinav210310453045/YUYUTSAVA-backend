"""Which files go with a request, when, and in the form each provider's builder accepts.

The request builders are the installed SDKs' own; nothing is sent.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace

from langchain_anthropic import ChatAnthropic
from langchain_aws import ChatBedrockConverse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_mistralai import ChatMistralAI
from langchain_openai import ChatOpenAI

from yuyutsava.llm.media import (
    KINDS,
    MediaLimits,
    accepts,
    learn_media,
    limits,
)
from yuyutsava.llm.quirks.attached_files import (
    FilePointer,
    file_tokens,
    file_tokens_released,
    files_field,
    message_with_files,
    pointers_in,
    text_without_lines,
    with_files,
)
from yuyutsava.text import internal_kwargs

ALL = frozenset(KINDS)
MIMES = {
    "image": "image/png",
    "pdf": "application/pdf",
    "audio": "audio/mpeg",
    "video": "video/mp4",
}


def target(type_: str, model: str, *, family: str | None = None, **entry: object) -> object:
    settings = {"accepts": None, "base_model": None, **entry}
    return SimpleNamespace(
        provider=type_,
        type=type_,
        model=model,
        family=family or type_,
        entry=SimpleNamespace(**settings),
    )


class Files(unittest.TestCase):
    def setUp(self) -> None:
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        self.room = Path(room.name)

    def file(self, kind: str, name: str, size: int = 10, tokens: int = 100) -> FilePointer:
        path = self.room / name
        path.write_bytes(name.encode().ljust(size, b"."))
        return FilePointer(name, kind, name, str(path), str(path), MIMES[kind], size, tokens)

    def sent(self, messages: list, **how: object) -> list[list[str]]:
        """The kinds of file in each message of the request."""
        how = {"kinds": ALL, "limits": MediaLimits(1000), "provider_type": "vertex", **how}
        out = []
        for message in with_files(messages, **how):
            blocks = message.content if isinstance(message.content, list) else []
            out.append([b["type"] for b in blocks if b["type"] != "text"])
        return out


class WhenAFileIsSent(Files):
    def test_a_video_goes_with_its_own_answer_only(self) -> None:
        asked = message_with_files("what is this", [self.file("video", "a.mp4")], id="1")
        steps = [asked, AIMessage("", tool_calls=[{"name": "t", "args": {}, "id": "c"}])]
        steps.append(ToolMessage("ok", tool_call_id="c"))
        self.assertEqual(self.sent(steps)[0], ["video"])
        later = [*steps, AIMessage("a cat"), HumanMessage("thanks")]
        self.assertEqual(self.sent(later), [[]] * 5)
        self.assertIs(
            with_files(later, kinds=ALL, limits=MediaLimits(9), provider_type="x")[0], asked
        )

    def test_a_note_to_the_model_does_not_end_the_turn(self) -> None:
        nudge = HumanMessage("reply now", additional_kwargs=internal_kwargs("retry_nudge"))
        messages = [message_with_files("", [self.file("pdf", "a.pdf")], id="1"), nudge]
        self.assertEqual(self.sent(messages)[0], ["file"])

    def test_pictures_stay_while_they_are_among_the_newest(self) -> None:
        messages = []
        for n in range(25):
            messages += [message_with_files("", [self.file("image", f"{n}.png")], id=str(n))]
            messages += [AIMessage("ok")]
        sent = self.sent(messages)[::2]
        self.assertEqual(sent, [[]] * 5 + [["image"]] * 20)

    def test_the_newest_files_win_the_room_there_is(self) -> None:
        old, new = self.file("image", "old.png", 60), self.file("image", "new.png", 60)
        messages = [message_with_files("", [old], id="1"), message_with_files("", [new], id="2")]
        self.assertEqual(self.sent(messages, limits=MediaLimits(100)), [[], ["image"]])

    def test_the_same_file_twice_is_sent_once(self) -> None:
        file = self.file("image", "a.png")
        messages = [message_with_files("", [file], id="1"), message_with_files("", [file], id="2")]
        self.assertEqual(self.sent(messages), [[], ["image"]])

    def test_a_kind_the_model_lacks_stays_a_line_and_it_is_told(self) -> None:
        messages = [message_with_files("look", [self.file("video", "a.mp4")], id="1")]
        out = with_files(
            messages, kinds=frozenset({"image"}), limits=MediaLimits(99), provider_type="anthropic"
        )
        self.assertEqual([b["type"] for b in out[0].content], ["text", "text"])
        self.assertIn("a.mp4", out[0].content[0]["text"])
        self.assertIn("You cannot be sent video", out[0].content[1]["text"])

    def test_a_file_that_is_gone_is_left_out(self) -> None:
        file = self.file("image", "a.png")
        Path(file.sent).unlink()
        self.assertEqual(self.sent([message_with_files("", [file], id="1")]), [[]])


class WhereAnOpenedFileGoes(Files):
    def turn(self) -> list:
        calls = [{"name": "tr_view_file", "args": {}, "id": i} for i in ("a", "b")]
        opened = [
            ToolMessage(
                "{}", tool_call_id=i, artifact=files_field([self.file("image", f"{i}.png")])
            )
            for i in ("a", "b")
        ]
        return [HumanMessage("look"), AIMessage("", tool_calls=calls), *opened]

    def test_inside_the_result_where_the_provider_reads_it_there(self) -> None:
        self.assertEqual(self.sent(self.turn()), [[], [], ["image"], ["image"]])

    def test_after_all_the_results_where_it_does_not(self) -> None:
        self.assertEqual(
            self.sent(self.turn(), provider_type="openai"), [[], [], [], [], ["image", "image"]]
        )


class WhatAMessageKeeps(Files):
    def test_pointers_and_no_bytes(self) -> None:
        file = self.file("video", "a.mp4", size=100_000)
        message = message_with_files("what is this", [file], id="1")
        self.assertLess(len(message.model_dump_json()), 1500)
        self.assertEqual(pointers_in(message.additional_kwargs), [file])
        self.assertEqual(text_without_lines(message.content, [file]), "what is this")
        self.assertEqual(
            text_without_lines(message_with_files("", [file], id="1").content, [file]), ""
        )

    def test_the_count_follows_what_is_sent(self) -> None:
        asked = message_with_files("", [self.file("video", "a.mp4", tokens=9000)], id="1")
        self.assertEqual(file_tokens([asked]), 9000)
        answered = [asked, AIMessage("a cat")]
        self.assertEqual(file_tokens_released(answered), 0)
        later = [*answered, HumanMessage("thanks")]
        self.assertEqual((file_tokens(later), file_tokens_released(later)), (0, 9000))


class WhatAModelAccepts(unittest.TestCase):
    def test_by_family_when_nothing_else_is_known(self) -> None:
        looks = {"image", "pdf"}
        for case, expected in (
            (target("vertex", "gemini-4-hydrogen", family="gemini"), set(KINDS)),
            (target("google", "gemini-3.8-flash"), set(KINDS)),
            (target("vertex", "claude-opus-5-6", family="anthropic"), looks),
            (target("bedrock", "us.anthropic.claude-sonnet-4-6-v1:0"), looks),
            (target("azure", "my-deployment", base_model="gpt-5.2"), looks),
            (target("azure", "my-deployment"), set()),
            (target("ollama", "llama3.2"), set()),
            (target("vertex", "zai-org/glm-5-maas", family="maas"), set()),
        ):
            with self.subTest(case.model):
                self.assertEqual(accepts(case), expected)

    def test_the_owner_then_the_provider_then_the_profile(self) -> None:
        profile = {"image_inputs": True, "pdf_inputs": False}
        mine = target("openrouter", "x/y")
        self.assertEqual(accepts(mine, profile), {"image"})
        learn_media("openrouter", [("x/y", frozenset({"pdf", "video"}))])
        # Its SDK has no form for a video.
        self.assertEqual(accepts(mine, profile), {"pdf"})
        mine.entry.accepts = []
        self.assertEqual(accepts(mine, profile), set())

    def test_limits_are_lower_for_other_models_on_vertex(self) -> None:
        gemini = limits(target("vertex", "gemini-4-hydrogen", family="gemini"))
        claude = limits(target("vertex", "claude-opus-5-6", family="anthropic"))
        self.assertGreater(gemini.total_bytes, claude.total_bytes)


class EveryRequestBuilderTakesThem(Files):
    """Attached by the user, and opened by a tool, on each route."""

    def conversation(self, kinds: frozenset[str]) -> list:
        files = [self.file(kind, f"{kind}.bin") for kind in KINDS if kind in kinds]
        call = {"name": "tr_view_file", "args": {}, "id": "abcdefghi"}
        opened = [self.file(kind, f"again-{kind}.bin") for kind in KINDS if kind in kinds]
        return [
            message_with_files("look", files, id="1"),
            AIMessage("", tool_calls=[call]),
            ToolMessage(
                "{}", tool_call_id="abcdefghi", name="tr_view_file", artifact=files_field(opened)
            ),
        ]

    def test_on_every_route(self) -> None:
        aws = {"aws_access_key_id": "x", "aws_secret_access_key": "x", "region_name": "us-east-1"}
        routes = (
            (target("google", "gemini-3.8-flash"), ChatGoogleGenerativeAI(model="m", api_key="x")),
            (
                target("anthropic", "claude-opus-5-6"),
                ChatAnthropic(model="claude-opus-5-6", api_key="x"),
            ),
            (target("openai", "gpt-5.2"), ChatOpenAI(model="gpt-5.2", api_key="x")),
            (
                target("mistral", "pixtral", accepts=["image"]),
                ChatMistralAI(model="m", api_key="x"),
            ),
            (
                target("bedrock", "us.anthropic.claude-sonnet-4-6-v1:0"),
                ChatBedrockConverse(model="anthropic.claude-sonnet-4-6-v1:0", **aws),
            ),
        )
        for where, model in routes:
            with self.subTest(where.type), warnings.catch_warnings():
                warnings.simplefilter("error", UserWarning)
                kinds = accepts(where)
                messages = with_files(
                    self.conversation(kinds),
                    kinds=kinds,
                    limits=limits(where),
                    provider_type=where.type,
                )
                body = self.built(where.type, model, messages)
                self.assertEqual(len(kinds) * 2, sum(body.count(m) for m in self.marks(where.type)))

    def built(self, type_: str, model: object, messages: list) -> str:
        if type_ == "google":
            return repr(model._prepare_request(messages))
        if type_ == "bedrock":
            from langchain_aws.chat_models.bedrock_converse import (  # noqa: PLC0415  only this route
                _messages_to_bedrock,
            )

            return repr(_messages_to_bedrock(messages))
        if type_ == "mistral":
            return json.dumps(model._create_message_dicts(messages, None)[0])
        return json.dumps(model._get_request_payload(messages))

    @staticmethod
    def marks(type_: str) -> tuple[str, ...]:
        return {
            "google": ("inline_data=Blob", "inlineData"),
            "anthropic": ('"media_type"',),
            "openai": ('"type": "image_url"', '"type": "file"', '"type": "input_audio"'),
            "mistral": ("data:image/png",),
            "bedrock": ("'image': {", "'document': {"),
        }[type_]


if __name__ == "__main__":
    unittest.main()
