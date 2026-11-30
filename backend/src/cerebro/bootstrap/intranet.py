"""The intranet access mode's process (ADR-0032). It checks its configuration; serving it comes with later steps."""

import sys
from collections.abc import MutableMapping, Sequence

from cerebro.bootstrap.diagnostics import owner_message
from cerebro.bootstrap.intranet_config import check_intranet
from cerebro.bootstrap.settings import ConfigurationError


def serve_intranet(arguments: Sequence[str], environment: MutableMapping[str, str]) -> int:
    try:
        check_intranet(arguments, environment)
    except ConfigurationError as error:
        print(f"cerebro: {error}", file=sys.stderr)
        return 2
    except Exception as error:
        print(f"cerebro: MCP server unavailable: {owner_message(error)}", file=sys.stderr)
        return 1
    # No unauthenticated adapter exists yet, so nothing is served.
    print(
        "cerebro: the configuration is valid, but the intranet access mode is not complete: this build serves nothing "
        "in it",
        file=sys.stderr,
    )
    return 2
