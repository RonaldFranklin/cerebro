"""``CEREBRO_ACCESS_MODE``: how people and agents are let in (ADR-0032). Read from the environment only."""

import os
import stat
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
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


def marked_for_intranet(content_repo: Path) -> bool:
    """Whether ``.git`` is a real directory that holds the mark as a regular file. Links count as neither."""
    git = content_repo / ".git"
    try:
        return stat.S_ISDIR(os.lstat(git).st_mode) and stat.S_ISREG(os.lstat(git / INTRANET_MARKER).st_mode)
    except OSError:
        return False
