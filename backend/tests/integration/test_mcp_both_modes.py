"""What an agent observes over ``/mcp``, once per access mode (ADR-0032). Only the credential and the start differ."""

import contextlib
import json
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from cerebro.application.dto import IssueAgentTokenRequest
from cerebro.bootstrap.container import build_container
from cerebro.bootstrap.serving import MAX_CONCURRENCY
from cerebro.domain.access import AccessCeiling, AccessContext, Scope
from cerebro.domain.enums import Sensitivity
from tests.integration import intranet_kit
from tests.integration.content_kit import RESTRICTED_MARKER, SSH_ID, VAULT_ID, SampleRepo
from tests.integration.test_mcp_transports import call, free_ports, post, serving
from tests.integration.test_mcp_write import CREATE


@dataclass
class Service:
    mode: str
    sample: SampleRepo
    port: int
    secret: str

    def send(self, payload: bytes, **options: Any) -> tuple[int, bytes]:
        return post(self.port, self.secret, payload, **options)

    def tool(self, name: str, arguments: dict[str, object]) -> dict[str, Any]:
        status, body = self.send(call(name, arguments))
        assert status == 200, body
        return dict(json.loads(body)["result"])


@contextmanager
def service(mode: str, tmp_path: Path) -> Iterator[Service]:
    """An instance of ``mode`` and a credential with every scope and the ceiling ``restricted``."""
    sample, config = intranet_kit.instance(tmp_path)
    if mode == "intranet":
        with intranet_kit.serving(config) as port:
            yield Service(mode, sample, port, intranet_kit.TOKEN)
        return
    container = build_container(sample.settings)
    issued = container.use_cases.issue_agent_token.execute(
        IssueAgentTokenRequest(agent="shared", scopes=frozenset(Scope), ceiling=AccessCeiling(Sensitivity.RESTRICTED)),
        AccessContext.for_owner(AccessCeiling(Sensitivity.RESTRICTED)),
    )
    private, public = free_ports(2)
    with serving(config, private, public):
        yield Service(mode, sample, private, issued.secret)


@pytest.fixture(scope="module", params=["standard", "intranet"])
def agent(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Service]:
    with service(request.param, tmp_path_factory.mktemp(request.param)) as running:
        yield running


def test_the_six_tools_are_listed(agent: Service) -> None:
    status, body = agent.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode())
    assert status == 200
    assert {tool["name"] for tool in json.loads(body)["result"]["tools"]} == {
        "cerebro_overview",
        "cerebro_search",
        "cerebro_read",
        "cerebro_neighbors",
        "cerebro_write",
        "cerebro_write_guide",
    }


def test_reads(agent: Service) -> None:
    assert agent.tool("cerebro_overview", {})["structuredContent"]["core"]
    assert agent.tool("cerebro_search", {"query": "SSH"})["structuredContent"]["results"]
    assert agent.tool("cerebro_neighbors", {"id": SSH_ID.value})["structuredContent"]["neighbors"]
    assert RESTRICTED_MARKER in json.dumps(agent.tool("cerebro_read", {"id": VAULT_ID.value}))
    assert agent.tool("cerebro_read", {"id": "absent-note"})["isError"]
    assert agent.tool("cerebro_write_guide", {})["structuredContent"]["areas"]


def test_a_write_is_validated_replayed_updated_and_guarded_against_a_stale_base(agent: Service) -> None:
    create: dict[str, object] = {**CREATE, "request_id": f"both-{agent.mode}"}
    first = agent.tool("cerebro_write", create)["structuredContent"]
    again = agent.tool("cerebro_write", create)["structuredContent"]
    assert (again["note_id"], again["revision"]) == (first["note_id"], first["revision"])
    read = agent.tool("cerebro_read", {"id": first["note_id"]})["structuredContent"]
    update: dict[str, object] = {
        "operation": "update",
        "target": first["note_id"],
        "base_hash": read["base_hash"],
        "frontmatter": CREATE["frontmatter"],
        "body": "Changed synthetic content.",
    }
    assert agent.tool("cerebro_write", update)["structuredContent"]["revision"] != first["revision"]
    stale = agent.tool("cerebro_write", {**update, "body": "Another change."})
    assert stale["isError"]
    assert stale["structuredContent"]["findings"][0]["code"] == "stale_base"
    secret = {**create, "request_id": f"secret-{agent.mode}", "body": "password = hunter2-very-secret-value"}
    refused = agent.tool("cerebro_write", secret)
    assert refused["isError"]
    assert "hunter2" not in json.dumps(refused)


def test_the_request_limits(agent: Service) -> None:
    overview = call("cerebro_overview", {})
    assert agent.send(overview, path="/mcp?access_token=x")[0] == 400
    assert agent.send(overview, headers={"Origin": "http://localhost"})[0] == 400
    assert agent.send(overview, headers={"Last-Event-ID": "1"})[0] == 404
    assert agent.send(b"x" * 65537)[0] == 413
    assert agent.send(b"{not json")[0] == 400
    status, body = agent.send(call("cerebro_search", {"query": "é" * 513}))
    assert status == 400
    assert "query must be a string" in json.loads(body)["error"]["message"]


def test_an_anonymous_caller_learns_nothing(agent: Service) -> None:
    for secret in ("invalid", agent.secret[:-1], agent.secret + "0"):
        for body in (call("cerebro_overview", {}), b"{not json", call("cerebro_write", {})):
            assert post(agent.port, secret, body)[0] == 401
            assert post(agent.port, secret, body, path="/mcp?x=1")[0] == 401


@pytest.mark.parametrize("mode", ["standard", "intranet"])
def test_a_connection_flood_gets_503_and_the_service_recovers(mode: str, tmp_path: Path) -> None:
    with service(mode, tmp_path) as agent:
        overview = call("cerebro_overview", {})
        with contextlib.ExitStack() as stack:
            for _ in range(MAX_CONCURRENCY):
                stack.enter_context(socket.create_connection(("127.0.0.1", agent.port), timeout=5))
            time.sleep(0.2)
            assert post(agent.port, "invalid", overview)[0] == 503
        time.sleep(0.2)
        assert post(agent.port, "invalid", overview)[0] == 401
