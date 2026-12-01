"""Characterization of the standard mode, written before the access mode existed (ADR-0032) and kept unchanged.

It pins what a caller can observe from the installed server and commands: statuses, bodies and headers of the browser
routes and their request rules on both listeners, the refusal of ``/mcp``, the served page, the owner commands and a
new content repository. A change of shared code must leave all of it as it is.
"""

import http.client
import json
import subprocess
import sys
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest

from cerebro.application.dto import IssueAgentTokenRequest
from cerebro.bootstrap.browser import owner_credentials
from cerebro.bootstrap.container import build_container
from cerebro.domain.access import AccessCeiling, AccessContext, Scope
from cerebro.domain.enums import Sensitivity
from tests.integration.content_kit import SSH_ID, VAULT_ID, make_sample_repo
from tests.integration.test_cli_bootstrap import SAMPLE, invoke
from tests.integration.test_mcp_transports import reserve_ports, serving

PASSWORD = "synthetic-owner-password"
INDEX = b"<html><head><title>fixture</title></head><body></body></html>"
NOTE = f"/api/notes/{SSH_ID.value}"
JSON = {"Content-Type": "application/json"}

# What the standard deployment's tunnel adds to every request.
CLOUDFLARE = {"Cf-Connecting-IP": "192.0.2.1", "Cf-Access-Jwt-Assertion": "synthetic.assertion"}

DENIED = {"error": "Access denied."}
INVALID = {"error": "Invalid request."}
ANONYMOUS = {"error": "Authentication required."}


class Standard:
    def __init__(self, ports: dict[str, int], token: str) -> None:
        self.ports = ports
        self.token = token

    def origin(self, listener: str) -> str:
        return f"https://localhost:{self.ports[listener]}"

    def send(
        self,
        listener: str,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.ports[listener], timeout=10)
        try:
            sent = {"Host": f"localhost:{self.ports[listener]}", **(headers or {})}
            conn.request(method, path, headers=sent, body=body)
            response = conn.getresponse()
            replied = {key.lower(): value for key, value in response.getheaders()}
            return (
                response.status,
                replied,
                b"" if "event-stream" in replied.get("content-type", "") else response.read(),
            )
        finally:
            conn.close()

    def login(self, listener: str) -> tuple[dict[str, str], dict[str, str]]:
        """The headers of a read and of a write in a new session."""
        headers = {**JSON, "Origin": self.origin(listener), "X-Cerebro-Request": "1"}
        status, replied, raw = self.send(
            listener, "POST", "/api/login", headers, json.dumps({"password": PASSWORD}).encode()
        )
        assert status == 200
        session = json.loads(raw)
        assert set(session) == {"csrf_token", "ceiling", "absolute_remaining_seconds"}
        cookie = replied["set-cookie"]
        name, _, attributes = cookie.partition("=")
        assert name == f"__Host-cerebro_{listener}"
        assert attributes.split("; ")[1:] == ["HttpOnly", "Path=/", "SameSite=strict", "Secure"]
        read = {"Cookie": cookie.split(";")[0]}
        write = {**read, **JSON, "Origin": self.origin(listener), "X-CSRF-Token": session["csrf_token"]}
        return read, write


@pytest.fixture(scope="module")
def standard(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Standard]:
    root = tmp_path_factory.mktemp("standard")
    sample = make_sample_repo(root)
    owner_credentials(sample.settings).provision(PASSWORD.encode())
    config = root / "instance.toml"
    config.write_text(SAMPLE.replace("keys/fernet.key", "secrets/cerebro.key"))
    dist = root / "dist"
    dist.mkdir()
    (dist / "index.html").write_bytes(INDEX)
    owner = AccessContext.for_owner(AccessCeiling(Sensitivity.RESTRICTED))
    issued = build_container(sample.settings).use_cases.issue_agent_token.execute(
        IssueAgentTokenRequest(
            agent="contract", scopes=frozenset({Scope.READ}), ceiling=AccessCeiling(Sensitivity.INTERNAL)
        ),
        owner,
    )
    with ExitStack() as reservation:
        private, public = reserve_ports(reservation, 2)
    with serving(config, private, public, extra=("--web-dist", str(dist))):
        yield Standard({"private": private, "public": public}, issued.secret)


def check_headers(replied: dict[str, str]) -> None:
    assert replied["cache-control"] == "no-store"
    assert replied["x-content-type-options"] == "nosniff"
    assert replied["referrer-policy"] == "no-referrer"
    policy = replied["content-security-policy"]
    nonce = policy.split("'nonce-")[1].split("'")[0]
    assert policy == (
        "default-src 'none'; script-src 'self'; "
        f"style-src 'self' 'nonce-{nonce}'; style-src-attr 'none'; "
        "connect-src 'self'; img-src 'self'; font-src 'self'; worker-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'"
    )


API_ROUTES = [
    ("GET", "/api/session"),
    ("GET", "/api/overview"),
    ("GET", "/api/search?q=ssh"),
    ("GET", "/api/graph"),
    ("GET", NOTE),
    ("GET", NOTE + "/neighbors"),
    ("GET", NOTE + "/changes"),
    ("GET", "/api/changes"),
    ("GET", "/api/changes/" + "0" * 40),
    ("GET", "/api/health"),
    ("GET", "/api/activity"),
    ("POST", "/api/logout"),
    ("POST", NOTE + "/validate"),
    ("PUT", NOTE),
    ("GET", "/api/unknown"),
    ("DELETE", NOTE),
    ("OPTIONS", "/api/overview"),
]


@pytest.mark.parametrize("listener", ["private", "public"])
@pytest.mark.parametrize(("method", "path"), API_ROUTES)
def test_every_api_route_requires_a_session(standard: Standard, listener: str, method: str, path: str) -> None:
    # Headers that an open mode would accept change nothing here.
    for extra in (
        {},
        {"X-Cerebro-Request": "1"},
        {"Origin": standard.origin(listener), "X-Cerebro-Request": "1", "Sec-Fetch-Site": "same-origin"},
        {"Authorization": "Bearer " + "a" * 64},
    ):
        status, replied, raw = standard.send(listener, method, path, extra)
        assert (status, json.loads(raw)) == (401, ANONYMOUS), extra
        check_headers(replied)


def test_the_sign_in_rules(standard: Standard) -> None:
    origin = {"Origin": standard.origin("private"), "X-Cerebro-Request": "1"}
    good = json.dumps({"password": PASSWORD}).encode()
    for headers, body, expected in [
        ({**JSON, "X-Cerebro-Request": "1"}, good, (403, DENIED)),
        ({**JSON, "Origin": standard.origin("private")}, good, (403, DENIED)),
        ({**origin, "Content-Type": "text/plain"}, good, (415, {"error": "JSON required."})),
        ({**origin, **JSON}, b"{}", (422, INVALID)),
        ({**origin, **JSON}, b'{"password":""}', (422, INVALID)),
    ]:
        status, _, raw = standard.send("private", "POST", "/api/login", headers, body)
        assert (status, json.loads(raw)) == expected, (headers, body)


def test_the_request_rules_of_a_session(standard: Standard) -> None:
    read, write = standard.login("private")
    status, replied, raw = standard.send("private", "GET", "/api/overview", read)
    assert status == 200
    check_headers(replied)
    assert set(json.loads(raw)) == {"core", "core_truncated", "core_words", "areas", "hubs"}
    # No request header of another mode is needed, and its refusals do not apply.
    for extra in ({"Sec-Fetch-Site": "cross-site"}, CLOUDFLARE, {"X-Cerebro-Request": "0"}):
        assert standard.send("private", "GET", "/api/overview", {**read, **extra})[0] == 200, extra
    without = {key: value for key, value in write.items() if key != "X-CSRF-Token"}
    draft = b'{"expected_hash":"' + b"0" * 64 + b'","note":{}}'
    for method, path, headers, body, expected in [
        ("GET", "/api/search?q=" + "a" * 9000, read, None, (422, INVALID)),
        ("GET", "/api/overview%0A", read, None, (422, INVALID)),
        ("GET", "/api/session?x=1", read, None, (422, INVALID)),
        ("GET", "/api/overview", {**read, "Content-Length": "1"}, b"x", (422, INVALID)),
        ("PUT", NOTE, without, draft, (403, DENIED)),
        ("PUT", NOTE, {**write, "X-CSRF-Token": "0" * 64}, draft, (403, DENIED)),
        ("PUT", NOTE, {**write, "Origin": "https://other.invalid"}, draft, (403, DENIED)),
        ("PUT", NOTE, {**write, "Content-Type": "text/plain"}, draft, (415, {"error": "JSON required."})),
        ("PUT", NOTE + "?x=1", write, draft, (422, INVALID)),
        ("PUT", NOTE, write, b"{", (422, INVALID)),
        ("PUT", NOTE, write, b'{"a":1,"a":2}', (422, INVALID)),
        ("PUT", NOTE, write, b"[" * 10 + b"]" * 10, (422, INVALID)),
        ("PUT", NOTE, write, b"x" * 70000, (413, {"error": "Request body too large."})),
        ("GET", "/api/changes?cursor=a&cursor=b", read, None, (422, INVALID)),
        ("GET", "/api/changes?other=1", read, None, (422, INVALID)),
        ("GET", "/api/activity?after=1", read, None, (422, INVALID)),
        ("POST", "/api/activity", read, None, (405, {"error": "Method not allowed."})),
    ]:
        status, replied, raw = standard.send("private", method, path, headers, body)
        assert (status, json.loads(raw)) == expected, (method, path, headers)
        check_headers(replied)
    status, replied, _ = standard.send("private", "GET", "/api/activity", read)
    assert (status, replied["content-type"]) == (200, "text/event-stream; charset=utf-8")


def test_the_health_report_names_both_listeners_and_no_mode(standard: Standard) -> None:
    read, _ = standard.login("private")
    report = json.loads(standard.send("private", "GET", "/api/health", read)[2])
    assert set(report) == {
        "ok",
        "notes_checked",
        "search_index_checked",
        "issues",
        "checked_at",
        "content",
        "last_backup",
        "tokens",
        "listeners",
    }
    assert report["listeners"] == [
        {"name": "private", "mcp_ceiling": "restricted", "browser_ceiling": "restricted"},
        {"name": "public", "mcp_ceiling": "internal", "browser_ceiling": "internal"},
    ]
    assert [(row["client"], row["state"]) for row in report["tokens"]] == [("contract", "active")]


def test_the_public_listener_stays_lower(standard: Standard) -> None:
    read, write = standard.login("public")
    assert standard.send("public", "GET", "/api/overview", {**read, **CLOUDFLARE})[0] == 200
    assert json.loads(standard.send("public", "GET", "/api/session", read)[2])["ceiling"] == "internal"
    assert standard.send("public", "GET", f"/api/notes/{VAULT_ID.value}", read)[0] == 404
    for method, path, headers in [
        ("GET", "/api/changes", read),
        ("GET", "/api/health", read),
        ("GET", "/api/activity", read),
        ("PUT", NOTE, write),
    ]:
        status, _, raw = standard.send("public", method, path, headers, b"{}" if method == "PUT" else None)
        assert (status, json.loads(raw)) == (403, DENIED), path
    private_read, _ = standard.login("private")
    assert standard.send("public", "GET", "/api/overview", private_read)[0] == 401


@pytest.mark.parametrize("listener", ["private", "public"])
def test_hosts_origins_the_page_and_mcp(standard: Standard, listener: str) -> None:
    status, _, raw = standard.send(listener, "GET", "/api/overview", {"Host": "other.invalid"})
    assert (status, json.loads(raw)) == (400, INVALID)
    status, _, raw = standard.send(listener, "GET", "/api/overview", {"Origin": "https://other.invalid"})
    assert (status, json.loads(raw)) == (403, DENIED)
    for path in ("/", "/login", "/health", f"/editor/{SSH_ID.value}"):
        status, replied, raw = standard.send(listener, "GET", path)
        assert status == 200, path
        check_headers(replied)
        nonce = replied["content-security-policy"].split("'nonce-")[1].split("'")[0]
        # The style nonce is all the server adds to the page.
        added = f'<meta name="cerebro-style-nonce" content="{nonce}">'.encode()
        assert raw == INDEX.replace(b"</head>", added + b"</head>")
    for method in ("GET", "POST", "DELETE"):
        status, replied, _ = standard.send(listener, method, "/mcp", {"Authorization": "Bearer " + "a" * 64})
        assert (status, replied["www-authenticate"]) == (401, "Bearer"), method


@pytest.mark.parametrize("listener", ["private", "public"])
def test_an_agent_is_served_through_the_tunnel(standard: Standard, listener: str) -> None:
    headers = {
        **JSON,
        **CLOUDFLARE,
        "Accept": "application/json, text/event-stream",
        "Authorization": "Bearer " + standard.token,
    }
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "cerebro_overview", "arguments": {}}}
    status, _, raw = standard.send(listener, "POST", "/mcp", headers, json.dumps(call).encode())
    assert status == 200
    assert "core" in json.loads(raw)["result"]["structuredContent"]


def test_the_owner_commands() -> None:
    usage = invoke("--help").stdout
    for command in ("init-content", "owner-password", "search", "read", "reindex", "health", "token"):
        assert command in usage
    assert "issue" in invoke("token", "--help").stdout


def test_a_new_content_repository_carries_no_mode(tmp_path: Path) -> None:
    config = tmp_path / "settings.toml"
    config.write_text(SAMPLE)
    assert invoke("--config", str(config), "init-content").returncode == 0
    assert not list((tmp_path / "content" / ".git").glob("cerebro-*intranet*"))


@pytest.mark.parametrize("command", ["cerebro-mcp", "cerebro-mcp-stdio"])
def test_the_server_commands_keep_their_options(command: str) -> None:
    done = subprocess.run(
        [str(Path(sys.executable).with_name(command)), "--help"], capture_output=True, text=True, timeout=30
    )
    assert done.returncode == 0
    shared = {"--host", "--private-port"}
    server = {"--container", "--config", "--public-port", "--enable-public", "--public-ceiling", "--web-dist"}
    server |= {"--public-browser-ceiling", "--private-origin", "--public-origin"}
    for option in shared | (server if command == "cerebro-mcp" else set()):
        assert option in done.stdout, option
