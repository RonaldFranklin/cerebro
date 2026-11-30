"""Browser origins in the exact form a browser serializes them."""

import ipaddress
import re
from collections.abc import Collection
from typing import Final
from urllib.parse import urlsplit

_DEFAULT_PORTS: Final = {"http": 80, "https": 443}


def parse_origin(value: str, schemes: Collection[str]) -> str:
    """Accept canonical origins of one of ``schemes`` ("http", "https"), including bracketed IPv6."""
    if not value.isascii() or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("invalid browser origin")
    parsed = urlsplit(value)
    if parsed.scheme not in schemes:
        raise ValueError("invalid browser origin")
    host = parsed.hostname or ""
    if ":" in host:
        host = f"[{ipaddress.IPv6Address(host).compressed}]"
    elif re.fullmatch(r"[0-9]+|0x[0-9a-f]*", host.rsplit(".", 1)[-1]):
        # Browsers parse domains ending in a number as IPv4, including hex/octal and shortened forms.
        # The configured origin must already use the canonical dotted-decimal spelling.
        try:
            host = str(ipaddress.IPv4Address(host))
        except ipaddress.AddressValueError:
            raise ValueError("invalid browser origin") from None
    elif not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")):
        raise ValueError("invalid browser origin")
    port = parsed.port
    default = _DEFAULT_PORTS[parsed.scheme]
    canonical = f"{parsed.scheme}://{host}" + (f":{port}" if port and port != default else "")
    if len(host) > 253 or "%" in host or value != canonical:
        raise ValueError("invalid browser origin")
    return canonical
