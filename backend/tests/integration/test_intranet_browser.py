"""The intranet edition's web UI over a real service: open to the network, closed to other web pages (ADR I-0001)."""

import contextlib
import http.client
import json
import ssl
import subprocess
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from cerebro.bootstrap.intranet import _origin
from cerebro.bootstrap.settings import ConfigurationError
from tests.integration.browser_tls import certificate, tls_relay
from tests.integration.content_kit import SSH_ID, VAULT_ID, SampleRepo
from tests.integration.test_intranet_mcp import SERVER, TOKEN, environment, instance, last_message, request
from tests.integration.test_mcp_transports import call, reserve_ports

FIELDS = (
    "title",
    "type",
    "area",
    "priority",
    "sensitivity",
    "status",
    "summary",
    "hub",
    "related",
    "superseded_by",
    "lang",
    "review_by",
    "body",
)
NOTE = f"/api/notes/{SSH_ID.value}"


@dataclass
class Service:
    sample: SampleRepo
    port: int
    origin: str
    tls: ssl.SSLContext | None
    process: subprocess.Popen[bytes]

    def open(
        self, method: str, path: str, headers: dict[str, str] | None = None, body: bytes | None = None
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        host, _, port = self.origin.partition("://")[2].partition(":")
        conn: http.client.HTTPConnection = (
            http.client.HTTPSConnection(host, int(port), context=self.tls, timeout=10)
            if self.tls
            else http.client.HTTPConnection(host, int(port), timeout=10)
        )
        conn.request(method, path, headers=headers or {}, body=body)
        return conn, conn.getresponse()

    def fetch(
        self, method: str, path: str, headers: dict[str, str] | None = None, body: object = None
    ) -> tuple[int, dict[str, str], bytes]:
        """A request as the web UI sends it, unless ``headers`` overrides (an empty value removes a header)."""
        sent = {"X-Cerebro-Request": "1"}
        if method not in {"GET", "HEAD"}:
            sent.update({"Origin": self.origin, "Content-Type": "application/json"})
        sent.update(headers or {})
        sent = {key: value for key, value in sent.items() if value}
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        conn, response = self.open(method, path, sent, data)
        try:
            replied = {key.lower(): value for key, value in response.getheaders()}
            assert "set-cookie" not in replied
            return response.status, replied, response.read()
        finally:
            conn.close()

    def edit(self) -> dict[str, Any]:
        status, _, raw = self.fetch("GET", NOTE)
        assert status == 200
        view = json.loads(raw)
        return {"expected_hash": view["content_hash"], "note": {name: view[name] for name in FIELDS}}


@contextmanager
def service(tmp_path: Path, scheme: str = "http") -> Iterator[Service]:
    sample, config = instance(tmp_path)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><head></head><body></body></html>")
    log = config.with_suffix(".log")
    with ExitStack() as stack:
        tls = None
        with ExitStack() as reservation:
            [port] = reserve_ports(reservation, 1)
            external = port
            if scheme == "https":
                server_tls, tls = certificate(tmp_path)
                external = stack.enter_context(tls_relay(port, server_tls))
        origin = f"{scheme}://localhost:{external}"
        with (
            log.open("ab") as output,
            subprocess.Popen(
                [SERVER, "--config", str(config), "--web-dist", str(dist)],
                env={**environment(port), "CEREBRO_ORIGIN": origin},
                stdout=output,
                stderr=subprocess.STDOUT,
            ) as process,
        ):
            try:
                for _ in range(1200):
                    assert process.poll() is None, "the server exited before startup"
                    with contextlib.suppress(OSError, http.client.HTTPException):
                        request(port, "GET", secret=None)
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail("the server did not start")
                yield Service(sample, port, origin, tls, process)
            finally:
                process.terminate()
                process.wait(timeout=10)
    assert TOKEN.encode() not in log.read_bytes()


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_the_owner_reads_edits_and_inspects_without_signing_in(tmp_path: Path, scheme: str) -> None:
    with service(tmp_path, scheme) as live:
        for path in ("/", "/search", "/graph", "/changes", "/health", f"/editor/{SSH_ID.value}"):
            status, headers, _ = live.fetch("GET", path, {"X-Cerebro-Request": ""})
            assert status == 200, path
            assert "default-src 'none'" in headers["content-security-policy"]
            assert "connect-src 'self'" in headers["content-security-policy"]
        for path in ("/api/overview", "/api/graph", "/api/health", f"/api/notes/{VAULT_ID.value}", "/api/changes"):
            status, headers, _ = live.fetch("GET", path)
            assert (status, headers["cache-control"]) == (200, "no-store"), path
        health = json.loads(live.fetch("GET", "/api/health")[2])
        assert health["listeners"] == [
            {"name": "intranet", "mcp_ceiling": "restricted", "browser_ceiling": "restricted"}
        ]
        draft = live.edit()
        draft["note"]["summary"] = "Edited without signing in, through the only listener of the intranet edition."
        assert live.fetch("POST", NOTE + "/validate", body=draft)[0] == 200
        status, _, raw = live.fetch("PUT", NOTE, body=draft)
        assert status == 200, raw
        assert last_message(live.sample).endswith("Written-by: owner")
        assert live.fetch("PUT", NOTE, body=draft)[0] == 409
        assert json.loads(live.fetch("GET", NOTE + "/changes")[2])["changes"]
        revision = json.loads(raw)["commit"]
        assert live.fetch("GET", f"/api/changes/{revision}")[0] == 200


def test_session_routes_do_not_exist(tmp_path: Path) -> None:
    with service(tmp_path) as live:
        for method, path in [("GET", "/api/session"), ("POST", "/api/login"), ("POST", "/api/logout")]:
            assert live.fetch(method, path, body={} if method == "POST" else None)[0] == 404
    assert not (live.sample.state_dir / "owner.verifier").exists()


def test_other_web_pages_are_refused(tmp_path: Path) -> None:
    with service(tmp_path) as live:
        draft = live.edit()
        head = last_message(live.sample)
        other = "http://other.invalid"
        for path in ("/api/overview", "/api/health", NOTE):
            for headers in (
                {"X-Cerebro-Request": ""},
                {"X-Cerebro-Request": "0"},
                {"Origin": other},
                {"Origin": "null"},
                {"Sec-Fetch-Site": "cross-site"},
                {"Sec-Fetch-Site": "same-site"},
            ):
                assert live.fetch("GET", path, headers)[0] == 403, (path, headers)
            for site in ("same-origin", "none"):
                assert live.fetch("GET", path, {"Sec-Fetch-Site": site})[0] == 200
        for headers, expected in (
            ({"Origin": ""}, 403),
            ({"Origin": other}, 403),
            ({"X-Cerebro-Request": ""}, 403),
            ({"Sec-Fetch-Site": "cross-site"}, 403),
            ({"Content-Type": "text/plain"}, 415),
            ({"Content-Type": ""}, 415),
        ):
            assert live.fetch("PUT", NOTE, headers, draft)[0] == expected, headers
        # No preflight is answered, so no other origin may send the header.
        preflight = {"X-Cerebro-Request": "", "Access-Control-Request-Method": "GET"}
        preflight["Access-Control-Request-Headers"] = "x-cerebro-request"
        for extra in ({"Origin": other}, {"Origin": live.origin}):
            for path in ("/api/overview", NOTE, "/api/activity"):
                status, replied, _ = live.fetch("OPTIONS", path, {**preflight, **extra})
                assert status in {403, 405}, (path, extra)
                assert not [name for name in replied if name.startswith("access-control-")]
        for method, path in [("HEAD", "/api/overview"), ("GET", "/api/overview/"), ("GET", "/api/%6Fverview")]:
            assert live.fetch(method, path, {"X-Cerebro-Request": ""})[0] == 403, (method, path)
        assert live.fetch("GET", "/api/activity/", {"X-Cerebro-Request": ""})[0] == 403
        # DNS rebinding: another name for the same address.
        for host in ("other.invalid", f"127.0.0.1:{live.port}", "localhost"):
            for path in ("/", "/api/overview", "/api/activity"):
                assert live.fetch("GET", path, {"Host": host})[0] == 400, (host, path)
        assert last_message(live.sample) == head


def test_request_limits_are_kept(tmp_path: Path) -> None:
    with service(tmp_path) as live:
        for path in ("/api/overview%0A", "/api/changes%0A", "/api/search?q=" + "a" * 9000):
            assert live.fetch("GET", path)[0] == 422, path
        assert live.fetch("PUT", NOTE + "?x=1", body=live.edit())[0] == 422
        assert live.fetch("GET", "/api/changes?cursor=a&cursor=b")[0] == 422
        assert live.fetch("GET", "/api/changes?other=1")[0] == 422
        assert live.fetch("GET", "/api/overview", {"Content-Length": "1"}, b"x")[0] == 422
        assert live.fetch("PUT", NOTE, body=b"x" * 70000)[0] == 413
        for body in (b"{", b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":"\\ud800"}', b"[" * 10 + b"]" * 10):
            assert live.fetch("PUT", NOTE, body=body)[0] == 422, body


def next_event(response: http.client.HTTPResponse) -> dict[str, str]:
    while line := response.readline():
        if line.startswith(b"data: "):
            return dict(json.loads(line[6:]))
    raise AssertionError("the stream ended without an event")


def test_live_activity_is_open_bounded_and_ends_at_shutdown(tmp_path: Path) -> None:
    with service(tmp_path) as live:
        read = call("cerebro_read", {"id": VAULT_ID.value})
        assert request(live.port, "POST", read, Mcp_Session_Id="codex.1")[0] == 200
        # No request header: ``EventSource`` cannot send one.
        streams = [live.open("GET", "/api/activity") for _ in range(4)]
        try:
            assert [response.status for _, response in streams] == [200] * 4
            first = streams[0][1]
            assert first.headers["content-type"].startswith("text/event-stream")
            assert first.headers["cache-control"] == "no-store"
            event = next_event(first)
            assert event.keys() == {"note_id", "verb", "client", "at"}
            assert (event["note_id"], event["verb"], event["client"]) == (VAULT_ID.value, "read", "codex")
            assert live.fetch("GET", "/api/activity")[0] == 429
            started = time.monotonic()
            live.process.terminate()
            for _, response in streams:
                while response.readline():
                    pass
            live.process.wait(timeout=8)
            assert time.monotonic() - started < 7
        finally:
            for conn, _ in streams:
                conn.close()


def test_live_activity_refuses_other_requests(tmp_path: Path) -> None:
    with service(tmp_path) as live:
        for method, path, headers, expected in [
            ("GET", "/api/activity", {"Sec-Fetch-Site": "cross-site"}, 403),
            ("GET", "/api/activity", {"Origin": "http://other.invalid"}, 403),
            ("POST", "/api/activity", {}, 405),
            ("GET", "/api/activity?after=1", {}, 422),
            ("GET", "/api/activity", {"Content-Length": "5"}, 422),
            ("GET", "/api/activity%0A", {}, 422),
        ]:
            status, _, raw = live.fetch(method, path, headers)
            assert status == expected, (method, path, headers)
            assert b"data:" not in raw


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost",
        "http://localhost:8765",
        "https://cerebro.example.invalid",
        "http://192.0.2.7:81",
        "http://[2001:db8::1]:8765",
        "https://localhost:80",
    ],
)
def test_browser_origins_may_be_http_or_https(origin: str) -> None:
    assert _origin(origin) == origin


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "localhost",
        "ftp://localhost",
        "http://localhost/",
        "http://localhost:80",
        "https://localhost:443",
        "http://Localhost",
        "http://user@localhost",
        "http://localhost?x",
        "http://127.1",
        "http://0x7f.0.0.1",
        "http://localhost:99999",
        "http://[::1%eth0]",
        "http://a..b",
        "http://localhost\n",
    ],
)
def test_other_origins_are_refused(origin: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        _origin(origin)
    assert "CEREBRO_ORIGIN" in str(caught.value)
