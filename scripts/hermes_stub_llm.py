#!/usr/bin/env python3
"""A deterministic OpenAI-compatible model, for end-to-end tests only.

It is *not* a model: it emits one ``search_memory`` tool call, then echoes the tool
result back as the final answer. That is enough to prove that Hermes Agent — the
real client, not a test harness — discovers the MCP tools, calls one, and receives
the note text.

No network, no key (a dummy header is accepted), no cost, no randomness.

Usage::

    python3 scripts/hermes_stub_llm.py --port 8931 --log /tmp/llm.log
"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

LOG_PATH = Path("/tmp/hermes-stub-llm.log")


def pick_tool(tools: list[dict[str, Any]], question: str = "") -> str | None:
    """Deterministic choice: 'hybrid' in the question selects the hybrid tool."""
    names = [tool.get("function", {}).get("name", "") for tool in tools]
    if "hybrid" in question.lower():
        for name in names:
            if "search_memory_hybrid" in name:
                return name
    for name in names:
        if name.endswith("search_memory"):
            return name
    for name in names:
        if "search_memory" in name:
            return name
    return names[0] if names else None


def record(entry: dict[str, Any]) -> None:
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False)[:4000] + "\n")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        """Silence access logs."""

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/v1/models"):
            self._send(200, {"object": "list", "data": [{"id": "stub-model", "object": "model"}]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        tools = body.get("tools", [])
        messages = body.get("messages", [])
        tool_messages = [message for message in messages if message.get("role") == "tool"]
        user = next(
            (message.get("content") for message in reversed(messages) if message.get("role") == "user"), ""
        )
        if isinstance(user, list):
            user = " ".join(part.get("text", "") for part in user if isinstance(part, dict))

        raw_user = str(user)
        hybrid_requested = raw_user.strip().lower().startswith("hybrid:")
        query_text = raw_user.strip()[len("hybrid:"):].strip() if hybrid_requested else raw_user
        chosen = pick_tool(tools, ("hybrid " if hybrid_requested else "") + query_text)
        record(
            {
                "chosen": chosen,
                "tool_call_names": [tool.get("function", {}).get("name") for tool in tools],
                "tool_results": [str(message.get("content"))[:4000] for message in tool_messages],
                "user": str(user)[:300],
            }
        )

        if chosen and not tool_messages:
            arguments = json.dumps({"query": query_text, "limit": 3})
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": chosen, "arguments": arguments},
                    }
                ],
            }
            finish = "tool_calls"
        else:
            excerpt = str(tool_messages[0].get("content"))[:800] if tool_messages else "no tool result"
            message = {"role": "assistant", "content": "ANSWER FROM TOOL: " + excerpt}
            finish = "stop"

        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            if finish == "tool_calls":
                call = message["tool_calls"][0]
                delta = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["function"]["name"],
                                "arguments": call["function"]["arguments"],
                            },
                        }
                    ],
                }
            else:
                delta = {"role": "assistant", "content": message["content"]}
            chunk = {
                "id": "stub-1",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "stub-model",
                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
            }
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode("utf-8"))
            final = {
                "id": "stub-1",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "stub-model",
                "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
            }
            self.wfile.write(("data: " + json.dumps(final) + "\n\n").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True
            return

        self._send(
            200,
            {
                "id": "stub-1",
                "object": "chat.completion",
                "created": 0,
                "model": "stub-model",
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )


def main(argv: list[str] | None = None) -> int:
    global LOG_PATH
    parser = argparse.ArgumentParser(description="Deterministic OpenAI-compatible stub.")
    parser.add_argument("--port", type=int, default=8931)
    parser.add_argument("--log", type=Path, default=LOG_PATH)
    args = parser.parse_args(argv)
    LOG_PATH = args.log
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    print(f"stub llm listening on 127.0.0.1:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
