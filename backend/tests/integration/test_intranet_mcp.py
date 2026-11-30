"""The intranet edition's ``/mcp`` over real sockets and the installed SDK client (ADR I-0001)."""

import asyncio
import contextlib
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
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
from cerebro.bootstrap.intranet import MAX_CONCURRENCY
from cerebro.bootstrap.observe import ObservedRead
from cerebro.domain.access import AccessCeiling, AccessContext
from cerebro.domain.enums import Sensitivity
from tests.integration.content_kit import (
    CORE_ID,
    RESTRICTED_MARKER,
    VAULT_ID,
    SampleRepo,
    make_sample_repo,
)
from tests.integration.test_cli_bootstrap import SAMPLE
from tests.integration.test_mcp_transports import call, free_port, post
from tests.integration.test_mcp_write import CREATE

SERVER = str(Path(sys.executable).with_name("cerebro-intranet"))
TOKEN = "fixture-token-" + "0123456789abcdef" * 3
OTHER = "fixture-other-" + "0123456789abcdef" * 3
RESTRICTED = AccessCeiling(Sensitivity.RESTRICTED)
MODES = ["legacy", "2026-07-28", "auto"]


def instance(tmp_path: Path) -> tuple[SampleRepo, Path]:
    sample = make_sample_repo(tmp_path)
    config = tmp_path / "instance.toml"
    config.write_text(SAMPLE.replace("keys/fernet.key", "secrets/cerebro.key"))
    return sample, config


def environment(port: int, token: str | None = TOKEN) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("CEREBRO_")}
    env["CEREBRO_PORT"] = str(port)
    if token is not None:
        env["CEREBRO_TOKEN"] = token
    return env


def request(
    port: int, method: str, body: bytes | None = None, *, secret: str | None = TOKEN, **headers: str
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        sent = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if secret is not None:
            sent["Authorization"] = "Bearer " + secret
        sent.update({key.replace("_", "-"): value for key, value in headers.items()})
        conn.request(method, "/mcp", body=body, headers=sent)
        response = conn.getresponse()
        replied = {key.lower(): value for key, value in response.getheaders()}
        return response.status, replied, response.read()
    finally:
        conn.close()


@contextmanager
def serving(config: Path) -> Iterator[int]:
    port = free_port()
    log = config.with_suffix(".log")
    with (
        log.open("ab") as output,
        subprocess.Popen(
            [SERVER, "--config", str(config)], env=environment(port), stdout=output, stderr=subprocess.STDOUT
        ) as process,
    ):
        try:
            for _ in range(1200):
                if process.poll() is not None:
                    pytest.fail("the server exited before startup")
                with contextlib.suppress(OSError, http.client.HTTPException):
                    request(port, "GET", secret=None)
                    break
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=0.05)
            else:
                pytest.fail("the server did not start")
            yield port
        finally:
            process.terminate()
            process.wait(timeout=10)
    assert TOKEN.encode() not in log.read_bytes()
    assert RESTRICTED_MARKER.encode() not in log.read_bytes()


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


@pytest.mark.parametrize("token", [None, "", "short-token", "a" * 31, "a" * 40 + "="])
def test_a_missing_short_or_malformed_token_stops_the_start(tmp_path: Path, token: str | None) -> None:
    _, config = instance(tmp_path)
    done = subprocess.run(
        [SERVER, "--config", str(config)], env=environment(free_port(), token), capture_output=True, timeout=30
    )
    assert done.returncode == 2
    assert done.stderr.startswith(b"cerebro: CEREBRO_TOKEN: ")
    if token:
        assert token.encode() not in done.stderr + done.stdout


@pytest.mark.parametrize(
    ("name", "value"), [("CEREBRO_HOST", "localhost"), ("CEREBRO_HOST", "fe80::1%eth0"), ("CEREBRO_PORT", "70000")]
)
def test_an_invalid_address_stops_the_start(tmp_path: Path, name: str, value: str) -> None:
    _, config = instance(tmp_path)
    done = subprocess.run(
        [SERVER, "--config", str(config)],
        env={**environment(free_port()), name: value},
        capture_output=True,
        timeout=30,
    )
    assert done.returncode == 2
    assert name.encode() in done.stderr


def test_the_token_is_not_a_command_line_argument() -> None:
    done = subprocess.run([SERVER, "--token", TOKEN], capture_output=True, timeout=30)
    assert done.returncode == 2
    assert TOKEN.encode() not in done.stderr + done.stdout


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


@pytest.mark.parametrize("entry_point", ["cerebro.bootstrap.intranet", "cerebro.bootstrap.cli"])
def test_importing_an_entry_point_reaches_no_removed_adapter(entry_point: str) -> None:
    code = f"import sys, {entry_point}; print('\\n'.join(sys.modules))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=30)
    removed = {"cli_tokens", "cli_owner", "browser_api", "browser_activity", "mcp_stdio"}
    loaded = set(done.stdout.split())
    assert not loaded & {f"cerebro.adapters.inbound.{name}" for name in removed}
    assert "cerebro.bootstrap.mcp" not in loaded


def test_request_limits_of_the_upstream_transport_are_kept(tmp_path: Path) -> None:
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
