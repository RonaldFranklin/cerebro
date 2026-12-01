"""The one fixed token of the intranet access mode (ADR-0032)."""

import re
from typing import Final

from cerebro.application.errors import ApplicationError

MIN_TOKEN_LENGTH: Final = 32
MAX_TOKEN_LENGTH: Final = 512
_TOKEN: Final = re.compile(r"[A-Za-z0-9_~-]+")


class InvalidStaticToken(ApplicationError):  # noqa: N818
    """The configured token cannot be used. The message never repeats it."""

    def __init__(self) -> None:
        super().__init__(
            f"the token must be {MIN_TOKEN_LENGTH} to {MAX_TOKEN_LENGTH} characters of A-Z, a-z, 0-9, '_', '~' or '-'"
        )


def check_static_token(token: str | None) -> str:
    """``token`` if it can serve as the fixed credential, else ``InvalidStaticToken``."""
    if (
        not isinstance(token, str)
        or not MIN_TOKEN_LENGTH <= len(token) <= MAX_TOKEN_LENGTH
        or _TOKEN.fullmatch(token) is None
    ):
        raise InvalidStaticToken
    return token
