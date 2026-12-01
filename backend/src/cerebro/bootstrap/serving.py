"""What the two access modes' HTTP processes share: the tool wiring and the server's settings."""

import socket
from collections.abc import Sequence

import uvicorn
from starlette.types import ASGIApp

from cerebro.adapters.inbound.mcp_tools import MCPTools
from cerebro.adapters.outbound.system.activity import MemoryActivityFeed
from cerebro.bootstrap.container import UseCases
from cerebro.bootstrap.observe import ObservedRead, ObservedWrite, bind_on_startup

MAX_CONCURRENCY = 128
"""Open connections plus running requests across all listeners; beyond it new requests get 503. A single owner's
clients use a handful, and the bound stays above cloudflared's default pool of 100 idle origin connections."""


def mcp_tools(cases: UseCases) -> MCPTools:
    """The agent tools, with successful reads and writes published as live activity."""
    return MCPTools(
        get_overview=cases.get_overview,
        search_notes=cases.search_notes,
        read_note=ObservedRead(cases.read_note, cases.record_activity),
        get_neighbors=cases.get_neighbors,
        agent_write=ObservedWrite(cases.agent_write, cases.record_activity),
        get_vocabulary=cases.get_vocabulary,
    )


def serve_app(
    app: ASGIApp, feed: MemoryActivityFeed, sockets: Sequence[socket.socket], servers: list[uvicorn.Server]
) -> int:
    """Serve ``app`` on the bound ``sockets`` until a signal. The server is added to ``servers`` before it runs, so
    that long-lived responses can watch it for shutdown."""
    config = uvicorn.Config(
        bind_on_startup(app, feed),
        proxy_headers=False,
        access_log=False,
        log_config=None,
        ws="none",
        http="h11",
        lifespan="on",
        # Live streams end on the shutdown signal; this bounds whatever else is still open.
        timeout_graceful_shutdown=5,
        limit_concurrency=MAX_CONCURRENCY,
    )
    server = uvicorn.Server(config)
    servers.append(server)
    server.run(sockets=list(sockets))
    return 0 if server.started else 1
