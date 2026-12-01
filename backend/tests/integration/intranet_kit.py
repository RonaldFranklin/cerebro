"""A running intranet instance: the installed ``cerebro-mcp`` over a marked content repository."""

import contextlib
import http.client
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.integration.content_kit import RESTRICTED_MARKER, SampleRepo, make_sample_repo
from tests.integration.test_cli_bootstrap import SAMPLE
from tests.integration.test_mcp_transports import free_port

SERVER = str(Path(sys.executable).with_name("cerebro-mcp"))
TOKEN = "fixture-token-" + "0123456789abcdef" * 3
OTHER = "fixture-other-" + "0123456789abcdef" * 3


def instance(tmp_path: Path) -> tuple[SampleRepo, Path]:
    sample = make_sample_repo(tmp_path)
    (sample.root / ".git" / "cerebro-intranet").write_text("intranet\n")
    config = tmp_path / "instance.toml"
    config.write_text(SAMPLE.replace("keys/fernet.key", "secrets/cerebro.key"))
    return sample, config


def environment(port: int) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("CEREBRO_")}
    env.update(
        CEREBRO_ACCESS_MODE="intranet",
        CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED="yes",
        CEREBRO_TOKEN=TOKEN,
        CEREBRO_PORT=str(port),
    )
    return env


def request(
    port: int, method: str, body: bytes | None = None, *, secret: str | None = TOKEN, path: str = "/mcp", **headers: str
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        sent = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if secret is not None:
            sent["Authorization"] = "Bearer " + secret
        sent.update({key.replace("_", "-"): value for key, value in headers.items()})
        conn.request(method, path, body=body, headers=sent)
        response = conn.getresponse()
        replied = {key.lower(): value for key, value in response.getheaders()}
        return response.status, replied, response.read()
    finally:
        conn.close()


@contextmanager
def serving(config: Path) -> Iterator[int]:
    """The port of a started instance. Afterwards its output holds the warning and neither the token nor note text."""
    port = free_port()
    log = config.with_suffix(".log")
    log.unlink(missing_ok=True)
    with (
        log.open("ab") as output,
        subprocess.Popen(
            [SERVER, "--config", str(config)], env=environment(port), stdout=output, stderr=subprocess.STDOUT
        ) as process,
    ):
        try:
            for _ in range(1200):
                if process.poll() is not None:
                    pytest.fail(f"the server exited before startup: {log.read_text()}")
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
    written = log.read_text()
    assert written.startswith("cerebro: WARNING: intranet access mode, no login."), written
    assert len(written.splitlines()) == 1, written
    assert TOKEN not in written
    assert RESTRICTED_MARKER not in written
