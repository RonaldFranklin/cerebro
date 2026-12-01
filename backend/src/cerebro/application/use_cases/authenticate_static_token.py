"""The one fixed token of the intranet access mode, and the name it attributes to a client (ADR-0032)."""

import hmac
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Final

from cerebro.application.errors import ApplicationError, AuthenticationFailed
from cerebro.application.token_support import hash_token_secret
from cerebro.domain.access import AccessCeiling, AccessContext, Agent, Scope, effective_ceiling
from cerebro.domain.enums import Sensitivity

MIN_TOKEN_LENGTH: Final = 32
MAX_TOKEN_LENGTH: Final = 512
_TOKEN: Final = re.compile(r"[A-Za-z0-9_~-]+")
_CEILING: Final = AccessCeiling(Sensitivity.RESTRICTED)

DEFAULT_CLIENT: Final = "agent"
MAX_CLIENT_LENGTH: Final = 64
_MAX_CLIENT_INPUT: Final = 512
_OTHER: Final = re.compile(r"[^a-z0-9_]+")
_TOKEN_ID_PREFIX: Final = "tok-"
"""Standard token ids start with it: a client name never does, so the two never share counters or replays."""


class InvalidStaticToken(ApplicationError):  # noqa: N818
    """The configured token cannot be used. The message never repeats it."""

    def __init__(self) -> None:
        super().__init__(
            f"the token must be {MIN_TOKEN_LENGTH} to {MAX_TOKEN_LENGTH} characters of A-Z, a-z, 0-9, '_', '~' or '-'"
        )


def client_name(raw: object) -> str:
    """The attribution name for what a client says it is called: a valid agent name and credential id, or ``agent``.

    This identifies; it authenticates nothing. The reserved ``owner`` and the form of token ids never result.
    """
    if not isinstance(raw, str):
        return DEFAULT_CLIENT
    decomposed = unicodedata.normalize("NFKD", raw[:_MAX_CLIENT_INPUT])
    plain = "".join(char for char in decomposed if not unicodedata.combining(char)).lower()
    name = _OTHER.sub("-", plain).lstrip("-_")[:MAX_CLIENT_LENGTH]
    if name in ("", "owner") or name.startswith(_TOKEN_ID_PREFIX):
        return DEFAULT_CLIENT
    return name


@dataclass(frozen=True, slots=True)
class StaticTokenRequest:
    secret: str = field(repr=False)
    listener: AccessCeiling
    client: object
    """The name the client declared, not yet normalized; ``None`` when it declared none."""


class AuthenticateStaticToken:
    """Whoever presents the configured token gets every scope and the ceiling ``restricted``, attributed to the name
    the client declared. Only the token's digest is kept."""

    def __init__(self, token: str | None) -> None:
        """Raises ``InvalidStaticToken`` unless ``token`` can serve as the fixed credential."""
        if (
            not isinstance(token, str)
            or not MIN_TOKEN_LENGTH <= len(token) <= MAX_TOKEN_LENGTH
            or _TOKEN.fullmatch(token) is None
        ):
            raise InvalidStaticToken
        self._expected = hash_token_secret(token).hexdigest.encode()

    def execute(self, request: StaticTokenRequest) -> AccessContext:
        secret: object = request.secret  # runtime guard: callers may hold untyped data
        # A configured token is ASCII, so nothing else can match; this also keeps hashing from failing.
        if not isinstance(secret, str) or len(secret) > MAX_TOKEN_LENGTH or not secret.isascii():
            raise AuthenticationFailed
        if not hmac.compare_digest(self._expected, hash_token_secret(secret).hexdigest.encode()):
            raise AuthenticationFailed
        name = client_name(request.client)
        return AccessContext(
            principal=Agent(name),
            token_id=name,
            ceiling=effective_ceiling(request.listener, _CEILING),
            scopes=frozenset(Scope),
        )


def check_static_token(token: str | None) -> str:
    """``token`` if it can serve as the fixed credential, else ``InvalidStaticToken``. The rule on its own, without
    building the use case's context."""
    AuthenticateStaticToken(token)
    assert token is not None
    return token
