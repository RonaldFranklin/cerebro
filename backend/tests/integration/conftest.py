"""The intranet edition keeps upstream test files unedited, so that merging ``main`` does not conflict (ADR I-0001).

Tests that start a removed entry point or run a removed command are left out here, each with its reason. Everything
else in those files keeps running; what still applies from the excluded tests is covered by ``test_intranet_*.py``.
"""

import pytest

# Whole files: every test needs agent tokens or the owner password.
collect_ignore = [
    "test_token_cli.py",  # `cerebro token`
    "test_owner_password_cli.py",  # `cerebro owner-password`
    "test_phase3_acceptance.py",  # token commands and the stdio bridge
    "test_phase7_acceptance.py",  # token commands and the stdio bridge
    "test_browser_transports.py",  # starts `cerebro-mcp` with two listeners and sessions
]

_NO_UPSTREAM_SERVER = "starts the removed `cerebro-mcp` entry point"
_NO_BRIDGE = "starts the removed `cerebro-mcp-stdio` entry point"
_ITS_FIXTURE = "its fixture issues a token and starts `cerebro-mcp`; see test_intranet_response_budgets.py"
REMOVED = {
    "test_mcp_response_budgets.py": {
        "test_each_response_fits_its_wire_budget": _ITS_FIXTURE,
        "test_a_lookup_of_three_calls_fits_the_token_budget": _ITS_FIXTURE,
        "test_response_sizes_stay_flat_as_notes_are_added": _ITS_FIXTURE,
    },
    "test_activity_stream.py": {
        "test_agent_reads_reach_the_owner_with_id_verb_client_and_time_only": _NO_UPSTREAM_SERVER,
        "test_refusals_carry_no_stream": _NO_UPSTREAM_SERVER,
        "test_open_streams_are_bounded_and_logout_ends_them": _NO_UPSTREAM_SERVER,
        "test_shutdown_ends_open_streams_quickly": _NO_UPSTREAM_SERVER,
    },
    "test_mcp_transports.py": {
        "test_real_listener_credentials_limits_and_logs": _NO_UPSTREAM_SERVER,
        "test_public_listener_ceiling_is_explicit_and_tokens_still_lower_it": _NO_UPSTREAM_SERVER,
        "test_connection_flood_gets_503_and_service_recovers": _NO_UPSTREAM_SERVER,
        "test_stdio_sdk_contract_and_offline": _NO_BRIDGE,
        "test_invalid_socket_configuration_rejected_before_wiring": _NO_UPSTREAM_SERVER,
        "test_each_authenticated_request_is_counted_once_and_refusals_never": _NO_UPSTREAM_SERVER,
    },
}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    removed = [item for item in items if getattr(item, "originalname", item.name) in REMOVED.get(item.path.name, {})]
    if removed:
        config.hook.pytest_deselected(items=removed)
        items[:] = [item for item in items if item not in removed]
