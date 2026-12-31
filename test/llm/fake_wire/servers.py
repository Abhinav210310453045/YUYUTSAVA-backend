"""A local server speaking each provider's streaming format, so nothing is billed.

Real SDKs connect to it and parse what it sends, which is the point: a fake model
would prove nothing about how a provider's thinking comes back or goes out again.

Scripted to fail first (:attr:`FakeWire.failures`), it answers with the provider's own
error instead, or starts an answer and breaks off.

Every model does the same two steps. With no tool result to read it thinks and calls
``ping``; with one it thinks again and answers. Each provider marks what it writes
(``CLAUDE``, ``GEMINI``, ``ROUTER``), so a test can see if one reached another.
"""

from __future__ import annotations

import base64
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

USAGE = {"input": 10, "output": 7, "thinking": 5}

Lines = Iterator[str]


def _sse(data: dict[str, Any], event: str = "") -> str:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data)}\n\n"


def _steps(body_has_result: bool, mark: str) -> tuple[str, str]:
    return f"{mark} THOUGHT", f"{mark} ANSWER" if body_has_result else ""


def _openai_chunk(delta: dict[str, Any], finish: str | None = None) -> str:
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    return _sse({"id": "c1", "object": "chat.completion.chunk", "model": "m", "choices": [choice]})


def _openai(body: dict[str, Any], *, details: bool) -> Lines:
    """OpenRouter sends ``reasoning`` and ``reasoning_details``; Ollama only the first."""
    answered = body["messages"][-1]["role"] == "tool"
    mark = "ROUTER" if details else "OLLAMA"
    thought, answer = _steps(answered, mark)
    yield _openai_chunk({"role": "assistant", "content": ""})
    delta: dict[str, Any] = {"reasoning": thought}
    if details:
        delta["reasoning_details"] = [
            {
                "type": "reasoning.text",
                "index": 0,
                "format": "anthropic-claude-v1",
                "text": thought,
                "signature": "ROUTER-SIG",
            }
        ]
    yield _openai_chunk(delta)
    if answered:
        yield _openai_chunk({"content": answer})
        yield _openai_chunk({}, "stop")
    else:
        function = {"name": "ping", "arguments": "{}"}
        call = {"index": 0, "id": f"{mark}-call", "type": "function", "function": function}
        yield _openai_chunk({"tool_calls": [call]})
        yield _openai_chunk({}, "tool_calls")
    usage = {
        "prompt_tokens": USAGE["input"],
        "completion_tokens": USAGE["output"],
        "total_tokens": USAGE["input"] + USAGE["output"],
        "completion_tokens_details": {"reasoning_tokens": USAGE["thinking"]},
    }
    yield _sse({"id": "c1", "object": "chat.completion.chunk", "choices": [], "usage": usage})
    yield "data: [DONE]\n\n"


def _claude_block(index: int, block: dict[str, Any], *deltas: dict[str, Any]) -> Lines:
    start = {"type": "content_block_start", "index": index, "content_block": block}
    yield _sse(start, "content_block_start")
    for delta in deltas:
        step = {"type": "content_block_delta", "index": index, "delta": delta}
        yield _sse(step, "content_block_delta")
    yield _sse({"type": "content_block_stop", "index": index}, "content_block_stop")


def _claude(body: dict[str, Any]) -> Lines:
    last = body["messages"][-1]["content"]
    answered = isinstance(last, list) and any(b.get("type") == "tool_result" for b in last)
    thought, answer = _steps(answered, "CLAUDE")
    usage = {"input_tokens": USAGE["input"], "output_tokens": 1}
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "m",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": usage,
    }
    yield _sse({"type": "message_start", "message": message}, "message_start")
    yield from _claude_block(
        0,
        {"type": "thinking", "thinking": "", "signature": ""},
        {"type": "thinking_delta", "thinking": thought},
        {"type": "signature_delta", "signature": "CLAUDE-SIG"},
    )
    if answered:
        yield from _claude_block(
            1, {"type": "text", "text": ""}, {"type": "text_delta", "text": answer}
        )
    else:
        yield from _claude_block(
            1,
            {"type": "tool_use", "id": "CLAUDE-call", "name": "ping", "input": {}},
            {"type": "input_json_delta", "partial_json": "{}"},
        )
    stop = {"stop_reason": "end_turn" if answered else "tool_use", "stop_sequence": None}
    end = {"type": "message_delta", "delta": stop, "usage": {"output_tokens": USAGE["output"]}}
    yield _sse(end, "message_delta")
    yield _sse({"type": "message_stop"}, "message_stop")


GEMINI_SIGNATURE = base64.b64encode(b"GEMINI-SIG").decode()


def _gemini_chunk(model: str, parts: list[dict[str, Any]], *, last: bool = False) -> str:
    candidate: dict[str, Any] = {"content": {"role": "model", "parts": parts}}
    # Every piece names its model, and the SDK goes by that for the shape of a reply.
    chunk: dict[str, Any] = {"candidates": [candidate], "modelVersion": model}
    if last:
        candidate["finishReason"] = "STOP"
        chunk["usageMetadata"] = {
            "promptTokenCount": USAGE["input"],
            "candidatesTokenCount": USAGE["output"] - USAGE["thinking"],
            "thoughtsTokenCount": USAGE["thinking"],
            "totalTokenCount": USAGE["input"] + USAGE["output"],
        }
    return _sse(chunk)


def _gemini(body: dict[str, Any], model: str) -> Lines:
    parts = body["contents"][-1]["parts"]
    answered = any("functionResponse" in part for part in parts)
    thought, answer = _steps(answered, "GEMINI")
    yield _gemini_chunk(model, [{"text": thought, "thought": True}])
    if answered:
        # In pieces, as it streams: the signature comes last, in a text part of its own.
        # The word "index" is here because joining such a reply once failed on it.
        yield _gemini_chunk(model, [{"text": answer}])
        yield _gemini_chunk(model, [{"text": " at index 3."}])
        yield _gemini_chunk(model, [{"text": "", "thoughtSignature": GEMINI_SIGNATURE}], last=True)
    else:
        call = {"functionCall": {"name": "ping", "args": {}}, "thoughtSignature": GEMINI_SIGNATURE}
        yield _gemini_chunk(model, [call], last=True)


@dataclass(frozen=True)
class Refusal:
    """An error to answer with: its status, its body, and any headers."""

    status: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)


#: Start an answer, then drop the connection.
BREAK_OFF = "break off"


@dataclass
class FakeWire:
    """One server for every provider. *seen* is each request's path and body, in order.

    *failures* are used up one per request, for requests whose path holds the key; a
    ``None`` among them is a request that goes well.
    """

    seen: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    failures: dict[str, list[Refusal | str | None]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        wire = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                wire.seen.append((self.path, body))
                failure = wire._failure(self.path)
                if isinstance(failure, Refusal):
                    self._refuse(failure)
                    return
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                if failure is not None:  # more promised than will be sent
                    self.send_header("content-length", "1000000")
                self.end_headers()
                lines = list(wire._reply(self.path, body))
                for line in lines[: len(lines) // 2] if failure is not None else lines:
                    self.wfile.write(line.encode())
                    self.wfile.flush()

            def _refuse(self, refusal: Refusal) -> None:
                payload = json.dumps(refusal.body).encode()
                self.send_response(refusal.status)
                for name, value in refusal.headers.items():
                    self.send_header(name, value)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}"

    def bodies(self, path_part: str) -> list[dict[str, Any]]:
        """Every request whose path holds *path_part*."""
        return [body for path, body in self.seen if path_part in path]

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _failure(self, path: str) -> Refusal | str | None:
        for part, script in self.failures.items():
            if part in path and script:
                return script.pop(0)
        return None

    def _reply(self, path: str, body: dict[str, Any]) -> Lines:
        if path.endswith("/chat/completions"):
            return _openai(body, details="/openrouter/" in path)
        if path.endswith("/v1/messages"):
            return _claude(body)
        return _gemini(body, path.rpartition("/")[2].partition(":")[0])
