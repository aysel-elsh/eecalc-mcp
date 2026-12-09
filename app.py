"""Hosted eecalc MCP server: streamable HTTP at /mcp, a landing page at /.

Vercel loads ``app`` from this file. Run it locally with
``uvicorn app:app --reload`` and point an MCP client at http://localhost:8000/mcp.

The server is stateless (every request stands alone) and every tool is a pure
calculation, so it scales to zero and needs no storage or auth.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import HTMLResponse  # noqa: E402

from eecalc_mcp.server import mcp  # noqa: E402

PAGE = (ROOT / "site" / "index.html").read_text(encoding="utf-8")


@mcp.custom_route("/", methods=["GET"])
async def home(request: Request) -> HTMLResponse:
    return HTMLResponse(PAGE, headers={"cache-control": "public, max-age=300"})


def _build():
    return mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        # A public, read-only server: DNS-rebinding protection is for servers on localhost.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


class _App:
    """Runs the MCP app's startup on the first request if the host never sent a lifespan event.

    Some serverless hosts call the app without ASGI lifespan, and the MCP session
    manager needs its task group running. One app instance per event loop keeps
    this correct whether the host reuses its loop or makes a new one.
    """

    def __init__(self) -> None:
        self._apps: dict[int, object] = {}
        self._ready: dict[int, asyncio.Event] = {}

    async def _ensure(self):
        key = id(asyncio.get_running_loop())
        if key not in self._apps:
            inner = _build()
            ready = asyncio.Event()
            self._apps[key], self._ready[key] = inner, ready

            async def keep_running():
                async with inner.router.lifespan_context(inner):
                    ready.set()
                    await asyncio.Event().wait()  # until the loop shuts down

            # keep a reference so the task isn't garbage-collected
            inner.state.lifespan_task = asyncio.create_task(keep_running())
        await self._ready[key].wait()
        return self._apps[key]

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            # Acknowledge startup/shutdown ourselves; the MCP app starts lazily above.
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await self._ensure()
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        inner = await self._ensure()
        await inner(scope, receive, send)


app = _App()
