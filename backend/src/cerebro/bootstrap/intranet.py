"""The intranet access mode's process (ADR-0032): one listener at ``restricted``. It serves ``/mcp`` behind the one
token; the web UI comes with a later step."""

import logging
import socket
import sys
from collections.abc import MutableMapping, Sequence

from cerebro.adapters.inbound.intranet_mcp import intranet_mcp
from cerebro.bootstrap.container import build_container
from cerebro.bootstrap.diagnostics import owner_message
from cerebro.bootstrap.intranet_config import IntranetConfig, check_intranet
from cerebro.bootstrap.serving import mcp_tools, serve_app
from cerebro.bootstrap.settings import ConfigurationError
from cerebro.domain.access import AccessCeiling
from cerebro.domain.enums import Sensitivity

_CEILING = AccessCeiling(Sensitivity.RESTRICTED)
WARNING = (
    "cerebro: WARNING: intranet access mode, no login. Whoever holds the one token reads and changes every note. "
    "Run it on a trusted internal network only."
)


def _serve(config: IntranetConfig) -> int:
    # Dependencies and HTTP parsers can log untrusted bytes on malformed requests. The server emits no request logs.
    logging.disable(logging.CRITICAL)
    family = socket.AF_INET6 if ":" in config.host else socket.AF_INET
    with socket.create_server((config.host, config.port), family=family) as listener:
        container = build_container(config.settings)
        container.start()
        cases = container.use_cases
        app = intranet_mcp(
            mcp_tools(cases), config.authenticate, {config.port: _CEILING}, cases.record_token_use.execute
        )
        print(WARNING, file=sys.stderr, flush=True)
        return serve_app(app, container.activity, [listener], [])


def serve_intranet(arguments: Sequence[str], environment: MutableMapping[str, str]) -> int:
    try:
        return _serve(check_intranet(arguments, environment))
    except ConfigurationError as error:
        print(f"cerebro: {error}", file=sys.stderr)
        return 2
    except Exception as error:
        print(f"cerebro: MCP server unavailable: {owner_message(error)}", file=sys.stderr)
        return 1
