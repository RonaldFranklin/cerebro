"""The intranet access mode's ``/mcp`` over real sockets and the installed SDK client (ADR-0032)."""

import asyncio
import contextlib
import json
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
from mcp import types
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from starlette.testclient import TestClient

from cerebro.adapters.inbound.intranet_mcp import intranet_mcp
from cerebro.adapters.inbound.mcp_tools import MCPTools
from cerebro.adapters.outbound.sqlite.usage import SqliteUsageCounters
from cerebro.application.activity import FollowActivityRequest
from cerebro.application.use_cases.authenticate_static_token import AuthenticateStaticToken
from cerebro.bootstrap.container import build_container
from cerebro.bootstrap.observe import ObservedRead
from cerebro.bootstrap.serving import MAX_CONCURRENCY
from cerebro.domain.access import AccessCeiling, AccessContext
from cerebro.domain.enums import Sensitivity
from tests.integration.content_kit import CORE_ID, RESTRICTED_MARKER, VAULT_ID, SampleRepo, make_sample_repo
from tests.integration.intranet_kit import OTHER, TOKEN, instance, request, serving
from tests.integration.test_mcp_transports import call, post
from tests.integration.test_mcp_write import CREATE

RESTRICTED = AccessCeiling(Sensitivity.RESTRICTED)
MODES = ["legacy", "2026-07-28", "auto"]


async def session(port: int, mode: str, name: str, calls: list[tuple[str, dict[str, object]]]) -> list[str]:
    async with (
        httpx2.AsyncClient(headers={"Authorization": "Bearer " + TOKEN}, trust_env=False) as http_client,
        Client(
            streamable_http_client(f"http://127.0.0.1:{port}/mcp", http_client=http_client),
            mode=mode,
            client_info=types.Implementation(name=name, version="1"),
            read_timeout_seconds=30,
        ) as client,
    ):
        listed = {tool.name for tool in (await client.list_tools()).tools}
        assert {"cerebro_write", "cerebro_write_guide", "cerebro_read"} <= listed
        results = []
        for tool, args in calls:
            result = await client.call_tool(tool, args)
            assert not result.is_error, result.model_dump_json()
            results.append(result.model_dump_json())
        return results


def counted_names(sample: SampleRepo) -> set[str]:
    summary = SqliteUsageCounters(sample.settings.state_dir / "usage.sqlite").summary(datetime.now(UTC))
    assert summary is not None
    return set(summary)


def last_message(sample: SampleRepo) -> str:
    done = subprocess.run(
        ["git", "-C", str(sample.root), "log", "-1", "--format=%B"], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.mark.parametrize("mode", MODES)
def test_the_token_has_full_access_and_commits_name_the_client(tmp_path: Path, mode: str) -> None:
    sample, config = instance(tmp_path)
    core: dict[str, object] = {
        "operation": "create",
        "request_id": "core-1",
        "frontmatter": {
            "area": "infrastructure",
            "title": "Second rule",
            "priority": "P0",
            "type": "core",
            "sensitivity": "internal",
            "summary": "A second synthetic core rule that only a credential with the core scope may create.",
        },
        "body": "Synthetic rule.",
    }
    with serving(config) as port:
        read, *_ = asyncio.run(
            session(port, mode, "Claude Code", [("cerebro_read", {"id": VAULT_ID.value}), ("cerebro_write", core)])
        )
        assert RESTRICTED_MARKER in read
        assert last_message(sample).splitlines()[-2] == "Written-by: claude-code"
        # Every request of that session was counted under its name: none fell back for lack of one.
        deadline = time.monotonic() + 10
        while not (counted := counted_names(sample)) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert counted == {"claude-code"}
        asyncio.run(session(port, mode, "owner", [("cerebro_write", dict(CREATE))]))
        assert last_message(sample).splitlines()[-2] == "Written-by: agent"
    assert counted_names(sample) == {"claude-code", "agent"}


def test_a_missing_or_wrong_token_is_refused_before_anything_is_parsed(tmp_path: Path) -> None:
    _, config = instance(tmp_path)
    overview = call("cerebro_overview", {})
    with serving(config) as port:
        assert request(port, "POST", overview)[0] == 200
        for secret in (None, OTHER, TOKEN[:-1], TOKEN + "0", ""):
            for method, body in [("POST", overview), ("POST", b"{not json"), ("GET", None), ("DELETE", None)]:
                status, headers, _ = request(port, method, body, secret=secret, Mcp_Session_Id="claude.1")
                assert (status, headers.get("www-authenticate")) == (401, "Bearer"), (secret, method)
                assert "mcp-session-id" not in headers
        assert request(port, "POST", b"x" * 65537, secret=OTHER)[0] == 413


def test_sessions_are_only_a_label(tmp_path: Path) -> None:
    sample, config = instance(tmp_path)
    initialize = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "Visual Studio Code", "version": "1"},
            },
        }
    ).encode()
    with serving(config) as port:
        status, headers, _ = request(port, "POST", initialize)
        assert status == 200
        label = headers["mcp-session-id"]
        assert label.startswith("visual-studio-code.")
        assert label != request(port, "POST", initialize)[1]["mcp-session-id"]
        for method in ("GET", "DELETE", "PUT", "PATCH"):
            status, headers, _ = request(port, method, Mcp_Session_Id=label)
            assert (status, headers["allow"]) == (405, "POST")
        # The label is accepted without any stored session, and whatever a client puts in it is normalized again.
        for number, (sent, written) in enumerate(
            [(label, "visual-studio-code"), ("OWNER.1", "agent"), ("A b.c.d", "a-b"), (None, "agent")]
        ):
            create: dict[str, object] = {
                **CREATE,
                "request_id": f"label-{number}",
                "body": f"Synthetic content {number}.",
            }
            extra = {} if sent is None else {"Mcp_Session_Id": sent}
            status, headers, body = request(port, "POST", call("cerebro_write", create), **extra)
            assert status == 200, body
            assert "mcp-session-id" not in headers
            assert f"Written-by: {written}" in last_message(sample)


def test_activity_names_the_client(tmp_path: Path) -> None:
    container = build_container(make_sample_repo(tmp_path).settings)
    container.start()
    cases = container.use_cases
    tools = MCPTools(
        get_overview=cases.get_overview,
        search_notes=cases.search_notes,
        read_note=ObservedRead(cases.read_note, cases.record_activity),
        get_neighbors=cases.get_neighbors,
        agent_write=cases.agent_write,
        get_vocabulary=cases.get_vocabulary,
    )
    app = intranet_mcp(tools, AuthenticateStaticToken(TOKEN), {80: RESTRICTED})
    subscription = cases.follow_activity.execute(
        FollowActivityRequest(wake=lambda: None), AccessContext.for_owner(RESTRICTED)
    )
    headers = {
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Mcp-Session-Id": "codex.1",
    }
    with TestClient(app, base_url="http://localhost") as client:
        read = call("cerebro_read", {"id": CORE_ID.value})
        assert client.post("/mcp", content=read, headers=headers).status_code == 200
    assert [(event.agent, event.verb) for event in subscription.take()] == [("codex", "read")]


def test_request_limits_of_the_transport_are_kept(tmp_path: Path) -> None:
    sample, config = instance(tmp_path)
    overview = call("cerebro_overview", {})
    with serving(config) as port:
        for status, kwargs in [
            (400, {"Origin": "http://localhost"}),
            (404, {"Last_Event_ID": "1"}),
        ]:
            assert request(port, "POST", overview, **kwargs)[0] == status
        assert post(port, TOKEN, overview, path="/mcp?access_token=x")[0] == 400
        assert request(port, "POST", b"x" * 65537)[0] == 413
        assert request(port, "POST", b"{not json")[0] == 400
        status, _, body = request(port, "POST", call("cerebro_search", {"query": "é" * 513}))
        assert status == 400
        assert "query must be a string" in json.loads(body)["error"]["message"]
        assert request(port, "POST", overview, secret=OTHER)[0] == 401
        assert request(port, "POST", overview)[0] == 200
    summary = SqliteUsageCounters(sample.settings.state_dir / "usage.sqlite").summary(datetime.now(UTC))
    assert summary is not None
    # Authenticated requests are counted once each; refused credentials and oversized bodies never.
    assert {name: sum(usage.hourly) for name, usage in summary.items()} == {"agent": 6}


def test_a_connection_flood_gets_503_and_the_service_recovers(tmp_path: Path) -> None:
    _, config = instance(tmp_path)
    with serving(config) as port:
        with contextlib.ExitStack() as stack:
            for _ in range(MAX_CONCURRENCY):
                stack.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5))
            time.sleep(0.2)
            assert request(port, "GET", secret=None)[0] == 503
        time.sleep(0.2)
        assert request(port, "GET", secret=None)[0] == 401


@pytest.mark.parametrize("header", ["Cf-Connecting-IP", "Cf-Access-Jwt-Assertion", "cf-connecting-ip"])
def test_a_request_through_a_cloudflare_tunnel_is_refused_whole(tmp_path: Path, header: str) -> None:
    sample, config = instance(tmp_path)
    overview = call("cerebro_overview", {})
    with serving(config) as port:
        for secret in (TOKEN, OTHER, None):
            for method, path in [("POST", "/mcp"), ("GET", "/mcp"), ("DELETE", "/mcp"), ("GET", "/"), ("POST", "/x")]:
                status, _, body = request(
                    port, method, overview if method == "POST" else None, secret=secret, path=path, **{header: "x"}
                )
                assert (status, body) == (403, b"Access denied."), (secret, method, path)
        # A header refuses; none selects or grants anything.
        assert request(port, "POST", overview, X_Forwarded_For="127.0.0.1")[0] == 200
        assert request(port, "POST", overview, secret=OTHER, X_Forwarded_For="127.0.0.1")[0] == 401
    summary = SqliteUsageCounters(sample.settings.state_dir / "usage.sqlite").summary(datetime.now(UTC))
    assert summary is not None
    assert sum(sum(usage.hourly) for usage in summary.values()) == 1


def test_only_mcp_is_served_and_the_instance_starts_again(tmp_path: Path) -> None:
    sample, config = instance(tmp_path)
    for run in range(2):
        with serving(config) as port:
            for path in ("/", "/health", "/api/overview", "/api/session", "/api/activity", "/mcp/"):
                for secret in (TOKEN, None):
                    status, replied, _ = request(
                        port, "GET", secret=secret, path=path, X_Cerebro_Request="1", Host=f"localhost:{port}"
                    )
                    assert status == 404, (run, path)
                    assert "set-cookie" not in replied
            assert request(port, "POST", call("cerebro_overview", {}))[0] == 200
        # The state the first run created holds no credential of the standard mode, so the checks accept it again.
        assert (sample.state_dir / "state.sqlite").is_file()
    assert not (sample.state_dir / "owner.verifier").exists()


def test_the_image_healthcheck_is_answered(tmp_path: Path) -> None:
    from tests.integration.test_image_healthcheck import DOCKERFILE

    [line] = [line for line in DOCKERFILE.read_text().splitlines() if line.strip().startswith('CMD ["python", "-c"')]
    script = json.loads(line.strip().removeprefix("CMD "))[2]
    _, config = instance(tmp_path)
    with serving(config) as port:
        done = subprocess.run(
            [sys.executable, "-c", script],
            env={"CEREBRO_ACCESS_MODE": "intranet", "CEREBRO_PORT": str(port)},
            timeout=30,
        )
    assert done.returncode == 0
