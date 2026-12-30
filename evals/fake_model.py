"""A free stand-in for a model: it works in the terminal, in the OpenAI format.

It finds the agent's command tool, runs one command with it and answers. Nothing is
billed, and nothing leaves this computer.

    python evals/fake_model.py --port 8765 --run "echo hello > hello.txt"
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

USAGE = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}


def next_step(body: dict[str, Any], command: str) -> dict[str, Any]:
    """The message to answer *body* with."""
    results = [m for m in body["messages"] if m["role"] == "tool"]
    tools = {t["function"]["name"] for t in body.get("tools", [])}
    if "execute" in tools and not results:
        call = ("execute", {"command": command})
    elif "tool_search" in tools and not results:
        call = ("tool_search", {"query": "select:tr_execute"})
    elif "tool_search" in tools and len(results) == 1:  # it is told of, never listed
        call = ("tr_execute", {"command": command, "reason": "to do the task"})
    else:
        return {"role": "assistant", "content": "Done."}
    function = {"name": call[0], "arguments": json.dumps(call[1])}
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"index": 0, "id": f"c{len(results)}", "type": "function", "function": function}
        ],
    }


class _Handler(BaseHTTPRequestHandler):
    to_run = ""

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        message = next_step(body, self.to_run)
        finish = "tool_calls" if message.get("tool_calls") else "stop"
        choice = {"index": 0, "finish_reason": finish}
        reply = {"id": "c1", "created": 0, "model": body.get("model", "m"), "usage": USAGE}
        if body.get("stream"):
            chunk = {**reply, "object": "chat.completion.chunk"}
            chunk["choices"] = [{**choice, "delta": message}]
            data, kind = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n", "text/event-stream"
        else:
            whole = {**reply, "object": "chat.completion"}
            whole["choices"] = [{**choice, "message": message}]
            data, kind = json.dumps(whole), "application/json"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(data.encode())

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
