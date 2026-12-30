"""A free stand-in for a model: it works in the terminal, in OpenAI's or Gemini's format.

It finds the agent's command tool, runs one command with it and answers. Nothing is
billed, and nothing leaves this computer. For Gemini on Google Cloud it also stands in
for Google's sign-in, so a login file made up for the test is enough.

    python evals/fake_model.py --port 8765 --run "echo hello > hello.txt"
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

#: A tool to call and what to call it with, or ``None`` when the work is done.
Step = tuple[str, dict[str, str]] | None


def next_step(tools: set[str], results: int, command: str) -> Step:
    """What to do after *results* tool calls have been answered."""
    if "execute" in tools and not results:
        return "execute", {"command": command}
    if "tool_search" in tools and not results:
        return "tool_search", {"query": "select:tr_execute"}
    if "tool_search" in tools and results == 1:  # it is told of, never listed
        return "tr_execute", {"command": command, "reason": "to do the task"}
    return None


def openai_reply(body: dict[str, Any], command: str) -> dict[str, Any]:
    results = sum(m["role"] == "tool" for m in body["messages"])
    tools = {t["function"]["name"] for t in body.get("tools", [])}
    step = next_step(tools, results, command)
    message: dict[str, Any] = {"role": "assistant", "content": "" if step else "Done."}
    if step:
        function = {"name": step[0], "arguments": json.dumps(step[1])}
        message["tool_calls"] = [
            {"index": 0, "id": f"c{results}", "type": "function", "function": function}
        ]
    streamed = bool(body.get("stream"))
    return {
        "id": "c1",
        "created": 0,
        "model": body.get("model", "m"),
        "object": "chat.completion.chunk" if streamed else "chat.completion",
        "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if step else "stop",
                "delta" if streamed else "message": message,
            }
        ],
    }


def gemini_reply(body: dict[str, Any], command: str) -> dict[str, Any]:
    parts = [p for content in body["contents"] for p in content.get("parts", [])]
    results = sum("functionResponse" in p for p in parts)
    declared = [d for t in body.get("tools", []) for d in t.get("functionDeclarations", [])]
    step = next_step({d["name"] for d in declared}, results, command)
    part = {"functionCall": {"name": step[0], "args": step[1]}} if step else {"text": "Done."}
    return {
        "candidates": [
            {"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}
        ],
        "usageMetadata": {
            "promptTokenCount": 100,
            "candidatesTokenCount": 10,
            "totalTokenCount": 110,
        },
    }


class _Handler(BaseHTTPRequestHandler):
    to_run = ""

    def do_POST(self) -> None:
        sent = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/token":  # Google's sign-in
            self._answer({"access_token": "free", "expires_in": 3600, "token_type": "Bearer"})
        elif "enerateContent" in self.path:
            reply = gemini_reply(json.loads(sent), self.to_run)
            self._answer(reply, streamed="streamGenerateContent" in self.path)
        else:
            body = json.loads(sent)
            streamed = bool(body.get("stream"))
            self._answer(openai_reply(body, self.to_run), streamed=streamed, end="data: [DONE]\n\n")

    def _answer(self, reply: dict[str, Any], *, streamed: bool = False, end: str = "") -> None:
        data = json.dumps(reply)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if streamed else "application/json")
        self.end_headers()
        self.wfile.write((f"data: {data}\n\n{end}" if streamed else data).encode())

    def log_message(self, *_args: Any) -> None:
        pass


def serve(port: int, command: str) -> ThreadingHTTPServer:
    """A server on this computer only, ready to be started."""
    handler = type("Handler", (_Handler,), {"to_run": command})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--run", required=True, help="the command it runs")
    args = parser.parse_args()
    serve(args.port, args.run).serve_forever()
