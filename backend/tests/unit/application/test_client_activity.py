"""The intranet edition's view of each client's recent use (ADR I-0001)."""

from datetime import UTC, datetime, timedelta

import pytest

from cerebro.application.dto import USAGE_HOURS, TokenActivityRequest
from cerebro.application.errors import PermissionDenied
from cerebro.application.use_cases.client_activity import MAX_CLIENTS, ClientActivity
from cerebro.domain.access import AccessCeiling, AccessContext, Agent, Scope
from cerebro.domain.enums import Sensitivity
from tests.fakes.system import FixedClock
from tests.fakes.usage import FakeUsageCounters

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
RESTRICTED = AccessCeiling(Sensitivity.RESTRICTED)
OWNER = AccessContext.for_owner(RESTRICTED)


def activity(counters: FakeUsageCounters) -> ClientActivity:
    return ClientActivity(counters, FixedClock(NOW))


def test_clients_are_listed_by_their_last_use() -> None:
    counters = FakeUsageCounters()
    counters.record("codex", NOW - timedelta(hours=2))
    counters.record("claude-code", NOW)
    counters.record("claude-code", NOW - timedelta(hours=1))
    counters.record("old", NOW - timedelta(days=3))
    rows = activity(counters).execute(TokenActivityRequest(), OWNER)
    assert [row.agent for row in rows] == ["claude-code", "codex", "old"]
    first = rows[0]
    assert (first.ceiling, first.scopes, first.state, first.usage_known) == (
        RESTRICTED,
        frozenset(Scope),
        "active",
        True,
    )
    assert first.last_used == NOW
    assert len(first.hourly) == USAGE_HOURS
    assert sum(first.hourly) == 2
    assert sum(rows[2].hourly) == 0


def test_no_use_lists_nobody() -> None:
    assert activity(FakeUsageCounters()).execute(TokenActivityRequest(), OWNER) == ()


def test_only_the_most_recent_clients_are_shown() -> None:
    counters = FakeUsageCounters()
    for number in range(MAX_CLIENTS + 5):
        counters.record(f"client-{number:03}", NOW - timedelta(seconds=number))
    rows = activity(counters).execute(TokenActivityRequest(), OWNER)
    assert [row.agent for row in rows] == [f"client-{number:03}" for number in range(MAX_CLIENTS)]


def test_unreadable_counters_are_reported_as_unknown() -> None:
    counters = FakeUsageCounters()
    counters.unavailable = True
    [row] = activity(counters).execute(TokenActivityRequest(), OWNER)
    assert (row.agent, row.usage_known, row.last_used, row.hourly) == ("agent", False, None, ())


@pytest.mark.parametrize(
    "ctx",
    [
        AccessContext.for_owner(AccessCeiling(Sensitivity.INTERNAL)),
        AccessContext(principal=Agent("codex"), token_id="codex", ceiling=RESTRICTED, scopes=frozenset(Scope)),
    ],
)
def test_only_the_restricted_owner_may_look(ctx: AccessContext) -> None:
    with pytest.raises(PermissionDenied):
        activity(FakeUsageCounters()).execute(TokenActivityRequest(), ctx)
