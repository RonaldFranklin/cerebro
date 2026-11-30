"""``CEREBRO_ACCESS_MODE``: how people and agents are let in (ADR-0032). Read from the environment only."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Final

from cerebro.bootstrap.settings import ConfigurationError

INTRANET_MARKER: Final = "cerebro-intranet"
"""A file in the content repository's ``.git`` that marks it for intranet use. It is never committed."""


class AccessMode(StrEnum):
    STANDARD = "standard"
    INTRANET = "intranet"


def read_access_mode(environment: Mapping[str, str]) -> AccessMode:
    """``standard`` when unset. Any other value than the two names, an empty one included, is an error."""
    value = environment.get("CEREBRO_ACCESS_MODE", AccessMode.STANDARD.value)
    try:
        return AccessMode(value)
    except ValueError:
        raise ConfigurationError("CEREBRO_ACCESS_MODE must be 'standard' or 'intranet', or unset") from None
