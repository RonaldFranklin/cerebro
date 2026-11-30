"""The startup checks of the intranet access mode (ADR-0032). They only read, and run before anything listens."""

import ipaddress
import os
import stat
from collections.abc import MutableMapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from cerebro.adapters.inbound.cli import ArgumentParser
from cerebro.adapters.inbound.input_limits import MAX_INPUT_BYTES
from cerebro.adapters.outbound.sqlite.standard_credentials import UnreadableState, has_token_records
from cerebro.application.use_cases.authenticate_static_token import InvalidStaticToken, check_static_token
from cerebro.bootstrap.access_mode import INTRANET_MARKER
from cerebro.bootstrap.container import STATE_FILE
from cerebro.bootstrap.origins import parse_origin
from cerebro.bootstrap.settings import ConfigurationError, Settings, load_settings

_DOCKER_MARKER = Path("/.dockerenv")
DEFAULT_PORT: Final = 8770
"""Apart from the standard listeners' ports, so that a forwarding rule left from them does not reach this one."""
_VERIFIER: Final = "owner.verifier"
_CONVERT: Final = "see the conversion steps of the intranet guide (ADR-0032)"
# The options of the standard access model: whether each takes a value.
_STANDARD_OPTIONS: Final = {
    "--host": True,
    "--private-port": True,
    "--private-origin": True,
    "--enable-public": False,
    "--public-port": True,
    "--public-origin": True,
    "--public-ceiling": True,
    "--public-browser-ceiling": True,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class IntranetConfig:
    """A configuration that passed every check. Only ``check_intranet`` builds one."""

    settings: Settings
    token: str = field(repr=False)
    host: str
    port: int
    origin: str
    web_dist: Path | None


def check_intranet(arguments: Sequence[str], environment: MutableMapping[str, str]) -> IntranetConfig:
    """Raise ``ConfigurationError``, naming the setting at fault and no secret, unless everything is coherent.

    The token is removed from ``environment``, so that nothing started later can inherit it.
    """
    secret = environment.pop("CEREBRO_TOKEN", None)
    parser = ArgumentParser(prog="cerebro-mcp", allow_abbrev=False, description="Intranet access mode.")
    parser.add_argument("--config", type=Path, help="read instance settings from a UTF-8 TOML file")
    parser.add_argument("--web-dist", type=Path, help="directory containing the built browser application")
    parser.add_argument("--container", action="store_true", help="bind all IPv4 container interfaces")
    for option, valued in _STANDARD_OPTIONS.items():
        if valued:
            parser.add_argument(option, dest=option, help="refused: standard access mode only")
        else:
            parser.add_argument(option, dest=option, action="store_const", const=True, help="refused: standard only")
    if sum(len(os.fsencode(item)) + 1 for item in arguments) > MAX_INPUT_BYTES:
        parser.error("argument limit exceeded")
    options = parser.parse_args(arguments)

    given = [option for option in _STANDARD_OPTIONS if getattr(options, option) is not None]
    if "CEREBRO_PRIVATE_PORT" in environment:
        given.append("CEREBRO_PRIVATE_PORT")
    if given:
        raise ConfigurationError(
            f"remove {', '.join(given)}: settings of the standard access mode, and CEREBRO_ACCESS_MODE is 'intranet'"
        )
    try:
        token = check_static_token(secret)
    except InvalidStaticToken as error:
        raise ConfigurationError(f"CEREBRO_TOKEN: {error}") from None
    if environment.get("CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED") != "yes":
        raise ConfigurationError(
            "set CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED=yes to acknowledge that the intranet access mode serves the web "
            "UI, with every note, to anyone who can reach it, without a login"
        )
    host, port = _address(options.container, environment)
    default_origin = "http://localhost" if port == 80 else f"http://localhost:{port}"
    try:
        origin = parse_origin(environment.get("CEREBRO_ORIGIN", default_origin), ("http", "https"))
    except ValueError:
        raise ConfigurationError(
            "CEREBRO_ORIGIN must be an origin as a browser writes it: http(s)://host[:port]"
        ) from None
    settings = load_settings(options.config, environment)
    _refuse_standard_credentials(settings.state_dir)
    _require_mark(settings.content_repo)
    return IntranetConfig(
        settings=settings, token=token, host=host, port=port, origin=origin, web_dist=options.web_dist
    )


def _address(container: bool, environment: MutableMapping[str, str]) -> tuple[str, int]:
    """Any numeric address may be bound: keeping the listener on the internal network is the operator's task."""
    if container:
        if "CEREBRO_HOST" in environment:
            raise ConfigurationError("give either --container or CEREBRO_HOST, not both")
        if not _DOCKER_MARKER.is_file():
            raise ConfigurationError("--container requires Docker")
        host = "0.0.0.0"
    else:
        host = environment.get("CEREBRO_HOST", "127.0.0.1")
        try:
            if "%" in host:
                raise ValueError
            host = str(ipaddress.ip_address(host))
        except ValueError:
            raise ConfigurationError("CEREBRO_HOST must be a numeric IP address") from None
    text = environment.get("CEREBRO_PORT", str(DEFAULT_PORT))
    if not (text.isascii() and text.isdecimal() and len(text) <= 5 and 1 <= int(text) <= 65535):
        raise ConfigurationError("CEREBRO_PORT must be a port number")
    return host, int(text)


def _refuse_standard_credentials(state_dir: Path) -> None:
    verifier = state_dir / _VERIFIER
    try:
        os.lstat(verifier)
    except FileNotFoundError:
        pass
    except OSError as error:
        raise ConfigurationError(f"cannot check for {verifier}: {error.strerror}") from None
    else:
        raise ConfigurationError(
            f"{verifier} holds the owner password of a standard instance, which this mode would ignore: {_CONVERT}"
        )
    database = state_dir / STATE_FILE
    try:
        found = has_token_records(database)
    except UnreadableState as error:
        raise ConfigurationError(f"cannot check {database} for agent tokens: {error}") from None
    if found:
        raise ConfigurationError(
            f"{database} holds agent token records of a standard instance, which this mode would ignore: {_CONVERT}"
        )


def _require_mark(content_repo: Path) -> None:
    git = content_repo / ".git"
    try:
        marked = stat.S_ISDIR(os.lstat(git).st_mode) and stat.S_ISREG(os.lstat(git / INTRANET_MARKER).st_mode)
    except OSError:
        marked = False
    if not marked:
        raise ConfigurationError(
            f"the content repository is not marked for intranet use (a regular file {INTRANET_MARKER} in its .git "
            f"directory): without a login every note in it would be open. For existing content, {_CONVERT}"
        )
