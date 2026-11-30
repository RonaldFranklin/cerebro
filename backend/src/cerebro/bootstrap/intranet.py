"""The intranet edition's process: one listener at ``restricted``, ``/mcp`` behind one fixed token and the web UI
without authentication (ADR I-0001).

Parts of ``bootstrap/mcp.py`` are mirrored here (the origin rules, the server settings and the wiring);
``tests/integration/test_intranet_drift.py`` fails when that file changes.
"""

import ipaddress
import logging
import os
import re
import socket
import sys
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

from cerebro.adapters.inbound.browser_assets import browser_assets
from cerebro.adapters.inbound.browser_edit import install_browser_edit
from cerebro.adapters.inbound.browser_history import install_browser_history
from cerebro.adapters.inbound.browser_http import BrowserListener, browser_http
from cerebro.adapters.inbound.browser_reads import BrowserReads, install_browser_reads
from cerebro.adapters.inbound.cli import ArgumentParser
from cerebro.adapters.inbound.input_limits import MAX_INPUT_BYTES
from cerebro.adapters.inbound.intranet_activity import intranet_activity
from cerebro.adapters.inbound.intranet_browser import intranet_browser_api
from cerebro.adapters.inbound.intranet_mcp import intranet_mcp
from cerebro.adapters.inbound.mcp_tools import MCPTools
from cerebro.adapters.inbound.read_views import ListenerCeilings
from cerebro.application.browser import BrowserBinding
from cerebro.application.use_cases.authenticate_static_token import AuthenticateStaticToken, InvalidStaticToken
from cerebro.application.use_cases.client_activity import ClientActivity
from cerebro.bootstrap.container import build_container
from cerebro.bootstrap.diagnostics import owner_message
from cerebro.bootstrap.observe import ObservedRead, ObservedWrite, bind_on_startup
from cerebro.bootstrap.settings import ConfigurationError, load_settings
from cerebro.domain.access import AccessCeiling
from cerebro.domain.enums import Sensitivity

MAX_CONCURRENCY = 128
"""Open connections plus running requests; beyond it new requests get 503."""
_CEILING = AccessCeiling(Sensitivity.RESTRICTED)


def _address(environment: Mapping[str, str]) -> tuple[str, int]:
    """Any numeric address may be bound: keeping the listener on the internal network is the operator's task."""
    host = environment.get("CEREBRO_HOST", "127.0.0.1")
    try:
        if "%" in host:
            raise ValueError
        host = str(ipaddress.ip_address(host))
    except ValueError:
        raise ConfigurationError("CEREBRO_HOST must be a numeric IP address") from None
    text = environment.get("CEREBRO_PORT", "8765")
    if not (text.isascii() and text.isdecimal() and len(text) <= 5 and 1 <= int(text) <= 65535):
        raise ConfigurationError("CEREBRO_PORT must be a port number")
    return host, int(text)


def _origin(value: str) -> str:
    """Accept canonical browser-serialized ``http`` and ``https`` origins, including bracketed IPv6."""
    refused = ConfigurationError("CEREBRO_ORIGIN must be an origin as a browser writes it: http(s)://host[:port]")
    if not value.isascii() or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        raise refused
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if ":" in host:
            host = f"[{ipaddress.IPv6Address(host).compressed}]"
        elif re.fullmatch(r"[0-9]+|0x[0-9a-f]*", host.rsplit(".", 1)[-1]):
            # Browsers parse domains ending in a number as IPv4, including hex/octal and shortened forms.
            # The configured origin must already use the canonical dotted-decimal spelling.
            host = str(ipaddress.IPv4Address(host))
        elif not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")):
            raise refused
        port = parsed.port
    except ValueError:
        raise refused from None
    default = {"http": 80, "https": 443}.get(parsed.scheme)
    canonical = f"{parsed.scheme}://{host}" + (f":{port}" if port and port != default else "")
    if default is None or len(host) > 253 or "%" in host or value != canonical:
        raise refused
    return canonical


def _default_origin(port: int) -> str:
    return "http://localhost" if port == 80 else f"http://localhost:{port}"


def serve() -> int:
    parser = ArgumentParser(prog="cerebro-intranet", allow_abbrev=False)
    parser.add_argument("--config", type=Path, help="read instance settings from a UTF-8 TOML file")
    parser.add_argument("--web-dist", type=Path, help="directory containing the built browser application")
    if sum(len(os.fsencode(item)) + 1 for item in sys.argv[1:]) > MAX_INPUT_BYTES:
        parser.error("argument limit exceeded")
    options = parser.parse_args()
    # Dependencies and HTTP parsers can log untrusted bytes on malformed requests. The server emits no request logs.
    logging.disable(logging.CRITICAL)
    try:
        try:
            # The token comes from the environment only: an argument would show in the process list.
            # It is removed from the environment, so nothing started later can inherit it.
            authenticate = AuthenticateStaticToken(os.environ.pop("CEREBRO_TOKEN", None))
        except InvalidStaticToken as error:
            raise ConfigurationError(f"CEREBRO_TOKEN: {error}") from None
        host, port = _address(os.environ)
        origin = _origin(os.environ.get("CEREBRO_ORIGIN", _default_origin(port)))
        settings = load_settings(options.config, os.environ)
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.create_server((host, port), family=family) as listener:
            container = build_container(settings)
            container.start()
            cases = container.use_cases
            tools = MCPTools(
                get_overview=cases.get_overview,
                search_notes=cases.search_notes,
                read_note=ObservedRead(cases.read_note, cases.record_activity),
                get_neighbors=cases.get_neighbors,
                agent_write=ObservedWrite(cases.agent_write, cases.record_activity),
                get_vocabulary=cases.get_vocabulary,
            )
            reads = BrowserReads(
                get_overview=cases.get_overview,
                search_notes=cases.search_notes,
                read_note=cases.read_note,
                get_neighbors=cases.get_neighbors,
                get_graph=cases.get_graph,
                health_report=cases.health_report,
                token_activity=ClientActivity(container.usage, container.clock),
                listeners=(ListenerCeilings(name="intranet", mcp=_CEILING, browser=_CEILING),),
            )
            api = intranet_browser_api(origin)
            install_browser_history(api, cases.history)
            install_browser_reads(api, reads)
            install_browser_edit(api, cases.owner_edit_note, cases.check_owner_edit)
            servers: list[uvicorn.Server] = []

            def stopping() -> bool:
                return any(server.should_exit for server in servers)

            live = intranet_activity(api, cases.follow_activity, cases.visible_activity, stopping)
            app = browser_http(
                intranet_mcp(tools, authenticate, {port: _CEILING}, cases.record_token_use.execute),
                {port: BrowserListener(BrowserBinding("intranet", origin), live)},
                browser_assets(options.web_dist),
            )
            config = uvicorn.Config(
                bind_on_startup(app, container.activity),
                proxy_headers=False,
                access_log=False,
                log_config=None,
                ws="none",
                http="h11",
                lifespan="on",
                timeout_graceful_shutdown=5,
                limit_concurrency=MAX_CONCURRENCY,
            )
            server = uvicorn.Server(config)
            servers.append(server)
            server.run(sockets=[listener])
            return 0 if server.started else 1
    except ConfigurationError as error:
        print(f"cerebro: {error}", file=sys.stderr)
        return 2
    except Exception as error:
        print(f"cerebro: server unavailable: {owner_message(error)}", file=sys.stderr)
        return 1
