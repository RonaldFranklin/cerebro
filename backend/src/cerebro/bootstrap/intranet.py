"""The intranet edition's process: one listener at ``restricted``, one fixed token (ADR I-0001).

Parts of ``bootstrap/mcp.py`` are mirrored here (the server settings and the tool wiring);
``tests/integration/test_intranet_drift.py`` fails when that file changes.
"""

import ipaddress
import logging
import os
import socket
import sys
from collections.abc import Mapping
from pathlib import Path

import uvicorn

from cerebro.adapters.inbound.cli import ArgumentParser
from cerebro.adapters.inbound.input_limits import MAX_INPUT_BYTES
from cerebro.adapters.inbound.intranet_mcp import intranet_mcp
from cerebro.adapters.inbound.mcp_tools import MCPTools
from cerebro.application.use_cases.authenticate_static_token import AuthenticateStaticToken, InvalidStaticToken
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


def serve() -> int:
    parser = ArgumentParser(prog="cerebro-intranet", allow_abbrev=False)
    parser.add_argument("--config", type=Path, help="read instance settings from a UTF-8 TOML file")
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
            app = intranet_mcp(tools, authenticate, {port: _CEILING}, cases.record_token_use.execute)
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
            server.run(sockets=[listener])
            return 0 if server.started else 1
    except ConfigurationError as error:
        print(f"cerebro: {error}", file=sys.stderr)
        return 2
    except Exception as error:
        print(f"cerebro: server unavailable: {owner_message(error)}", file=sys.stderr)
        return 1
