"""The upstream response budgets, measured against the intranet mode's server. Fixture content, budgets and
assertions are upstream's; only the way the server is started and authenticated differs."""

import json
from pathlib import Path

import pytest

from tests.integration import test_mcp_response_budgets as upstream
from tests.integration.content_kit import make_sample_repo
from tests.integration.intranet_kit import TOKEN, serving
from tests.integration.test_cli_bootstrap import SAMPLE
from tests.integration.test_mcp_transports import call


def _responses(directory: Path, other_notes: int) -> upstream.Responses:
    directory.mkdir()
    make_sample_repo(directory, notes=upstream._knowledge_base(other_notes))
    (directory / "content" / ".git" / "cerebro-intranet").write_text("intranet\n")
    config = directory / "instance.toml"
    config.write_text(SAMPLE.replace("keys/fernet.key", "secrets/cerebro.key"))
    payloads = {
        "tools/list": json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode(),
        "overview": call("cerebro_overview", {}),
        "search": call("cerebro_search", {"query": "how do I access the server over SSH"}),
        "read": call("cerebro_read", {"id": upstream._TARGET.value}),
        "write_guide": call("cerebro_write_guide", {}),
    }
    with serving(config) as port:
        return {name: upstream._measure(port, TOKEN, payload) for name, payload in payloads.items()}


@pytest.fixture(scope="module")
def bases(tmp_path_factory: pytest.TempPathFactory) -> tuple[upstream.Responses, upstream.Responses]:
    root = tmp_path_factory.mktemp("intranet-budgets")
    return _responses(root / "small", 20), _responses(root / "large", 140)


@pytest.mark.parametrize("name", upstream.WIRE_BUDGETS)
def test_each_response_fits_its_wire_budget(bases: tuple[upstream.Responses, upstream.Responses], name: str) -> None:
    upstream.test_each_response_fits_its_wire_budget(bases, name)


def test_a_lookup_of_three_calls_fits_the_token_budget(
    bases: tuple[upstream.Responses, upstream.Responses],
) -> None:
    upstream.test_a_lookup_of_three_calls_fits_the_token_budget(bases)


def test_response_sizes_stay_flat_as_notes_are_added(
    bases: tuple[upstream.Responses, upstream.Responses],
) -> None:
    upstream.test_response_sizes_stay_flat_as_notes_are_added(bases)
