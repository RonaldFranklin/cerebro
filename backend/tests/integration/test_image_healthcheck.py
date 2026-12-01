"""The one container image's healthcheck probes ``/mcp`` on the port of the configured mode (ADR-0032)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

DOCKERFILE = Path(__file__).resolve().parents[3] / "Dockerfile"
# Stands in for the connection: records where the probe goes and answers with the given status.
_STUB = """
import http.client, sys
class Connection:
    def __init__(self, host, port, timeout): print(host, port)
    def request(self, method, path): print(method, path)
    def getresponse(self): return type("Response", (), {"status": int(sys.argv[1])})()
http.client.HTTPConnection = Connection
"""


def probe(environment: dict[str, str], status: int = 401) -> tuple[int, str]:
    [line] = [line for line in DOCKERFILE.read_text().splitlines() if line.strip().startswith('CMD ["python", "-c"')]
    script = json.loads(line.strip().removeprefix("CMD "))[2]
    done = subprocess.run(
        [sys.executable, "-c", _STUB + script, str(status)],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return done.returncode, done.stdout


@pytest.mark.parametrize(
    ("environment", "port"),
    [
        ({}, 8765),
        ({"CEREBRO_ACCESS_MODE": "standard"}, 8765),
        ({"CEREBRO_PRIVATE_PORT": "18765"}, 18765),
        # The intranet variables mean nothing to a standard instance, and the reverse.
        ({"CEREBRO_PORT": "9000"}, 8765),
        ({"CEREBRO_ACCESS_MODE": "intranet"}, 8770),
        ({"CEREBRO_ACCESS_MODE": "intranet", "CEREBRO_PORT": "9000"}, 9000),
    ],
)
def test_the_probe_follows_the_mode(environment: dict[str, str], port: int) -> None:
    assert probe(environment) == (0, f"127.0.0.1 {port}\nGET /mcp\n")


def test_only_a_refusal_is_healthy() -> None:
    assert probe({}, status=200)[0] == 1


def test_the_image_sets_no_port_of_either_mode() -> None:
    settings = [line for line in DOCKERFILE.read_text().splitlines() if line.startswith("ENV ")]
    assert settings
    assert not any("CEREBRO_" in line for line in settings)
    assert 'CMD ["cerebro-mcp", "--container", "--web-dist", "/opt/cerebro/web"]' in DOCKERFILE.read_text()
