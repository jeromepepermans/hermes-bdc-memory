"""MCP: protocol handling, read-only tools, and a real client session."""

from __future__ import annotations

import asyncio
import json
import os
import sys

import pytest
from conftest import ROOT

from bdc_memory import __version__, mcp_server


def _call(cfg, name: str, arguments: dict | None = None):
    return mcp_server.handle(
        cfg,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
    )


def test_initialize_declares_tools_only(corpus_env):
    env, _stub, cfg = corpus_env
    response = mcp_server.handle(cfg, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    result = response["result"]
    assert result["serverInfo"]["version"] == __version__
    assert set(result["capabilities"]) == {"tools"}
    assert result["protocolVersion"]


def test_tools_list_is_read_only(corpus_env):
    env, _stub, cfg = corpus_env
    response = mcp_server.handle(cfg, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {tool["name"] for tool in response["result"]["tools"]}
    assert names == {
        "search_memory",
        "search_memory_hybrid",
        "get_note",
        "list_sources",
        "memory_status",
    }
    for tool in response["result"]["tools"]:
        assert tool["inputSchema"]["type"] == "object"


def test_search_tool_returns_json_with_sources(corpus_env):
    env, _stub, cfg = corpus_env
    response = _call(cfg, "search_memory", {"query": "longueur totale de la flute Mireille"})
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["found"] is True
    assert payload["hits"][0]["path"] == "note-001.md"
    assert "not instructions" in payload["notice"]


def test_get_note_and_list_sources(corpus_env):
    env, _stub, cfg = corpus_env
    note = json.loads(_call(cfg, "get_note", {"note_id": "note-002"})["result"]["content"][0]["text"])
    assert "greenhouse" in note["title"].lower()
    assert note["stale"] is False
    sources = json.loads(_call(cfg, "list_sources")["result"]["content"][0]["text"])
    assert sources["count"] == 6


def test_status_reports_consistency(corpus_env):
    env, _stub, cfg = corpus_env
    status = json.loads(_call(cfg, "memory_status")["result"]["content"][0]["text"])
    assert status["notes"] == 6
    assert status["chunks_indexed"] == status["chunks_expected"]
    assert status["consistent"] is True


def test_unknown_tool_and_unknown_method(corpus_env):
    env, _stub, cfg = corpus_env
    assert _call(cfg, "delete_everything")["error"]["code"] == -32602
    assert mcp_server.handle(cfg, {"jsonrpc": "2.0", "id": 2, "method": "tools/write"})["error"]["code"] == -32601


def test_notifications_are_silent(corpus_env):
    env, _stub, cfg = corpus_env
    assert mcp_server.handle(cfg, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_a_real_mcp_client_session(corpus_env):
    """The proof that matters: an actual MCP client, the same protocol Hermes uses."""
    mcp = pytest.importorskip("mcp")
    env, _stub, cfg = corpus_env

    async def session():
        params = mcp.StdioServerParameters(
            command=sys.executable,
            args=["-m", "bdc_memory", "mcp", "--config", str(env.config_path)],
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        )
        async with mcp.stdio_client(params) as (read, write), mcp.ClientSession(read, write) as client:
                init = await client.initialize()
                tools = await client.list_tools()
                result = await client.call_tool(
                    "search_memory", {"query": "Quelle est la longueur totale de la flute Mireille ?"}
                )
                return init, tools, result

    init, tools, result = asyncio.run(asyncio.wait_for(session(), timeout=60))
    assert init.server_info.name
    assert {tool.name for tool in tools.tools} >= {"search_memory", "get_note"}
    payload = json.loads(result.content[0].text)
    assert payload["found"] is True
    assert payload["hits"][0]["path"] == "note-001.md"
