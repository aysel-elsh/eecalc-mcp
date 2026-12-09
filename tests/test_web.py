"""The hosted app (app.py): landing page, and MCP over HTTP without an ASGI lifespan."""

import sys
from pathlib import Path

import anyio
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import app  # noqa: E402

HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


async def _post(body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        return await c.post("/mcp", json=body, headers=HEADERS)


async def _get(path):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        return await c.get(path)


def test_landing_page():
    r = anyio.run(_get, "/")
    assert r.status_code == 200
    assert "eecalc-mcp" in r.text


def test_initialize_and_call_tool_each_in_a_fresh_event_loop():
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }
    r = anyio.run(_post, init)
    assert r.status_code == 200, r.text
    assert r.json()["result"]["serverInfo"]["name"] == "eecalc"

    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "resistor_color_code", "arguments": {"value_ohm": "4k7"}},
    }
    r = anyio.run(_post, call)  # new event loop, like a fresh serverless invocation
    assert r.status_code == 200, r.text
    assert r.json()["result"]["structuredContent"]["bands"] == ["yellow", "violet", "red", "gold"]
