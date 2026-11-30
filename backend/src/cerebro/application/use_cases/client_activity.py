"""``ClientActivity``: the intranet edition's view of each client's recent use (ADR I-0001)."""

from typing import Final

from cerebro.application.access import require_restricted_owner
from cerebro.application.dto import TokenActivityRequest, TokenActivityRow, TokenUsage
from cerebro.application.ports.system import Clock
from cerebro.application.ports.usage import UsageCounters
from cerebro.application.use_cases.authenticate_static_token import DEFAULT_CLIENT
from cerebro.domain.access import AccessCeiling, AccessContext, Scope
from cerebro.domain.enums import Sensitivity

MAX_CLIENTS: Final = 100
"""A client chooses its name, so the stored names are unbounded: only the most recently used are shown."""


class ClientActivity:
    """Owner only, with the ceiling ``restricted``. It answers the Health report in the place of ``TokenActivity``:
    every client holds the one token, so each row carries its ceiling and scopes."""

    def __init__(self, counters: UsageCounters, clock: Clock) -> None:
        self._counters = counters
        self._clock = clock

    def execute(self, request: TokenActivityRequest, ctx: AccessContext) -> tuple[TokenActivityRow, ...]:
        require_restricted_owner(ctx, "read client activity")
        usage = self._counters.summary(self._clock.now())
        if usage is None:
            return (_row(DEFAULT_CLIENT, None),)  # one row that says the counters cannot be read
        by_name = sorted(usage.items())
        newest = sorted(by_name, key=lambda item: item[1].last_used, reverse=True)
        return tuple(_row(name, used) for name, used in newest[:MAX_CLIENTS])


def _row(name: str, used: TokenUsage | None) -> TokenActivityRow:
    return TokenActivityRow(
        agent=name,
        ceiling=AccessCeiling(Sensitivity.RESTRICTED),
        scopes=frozenset(Scope),
        state="active",
        usage_known=used is not None,
        last_used=used.last_used if used else None,
        hourly=used.hourly if used else (),
    )
