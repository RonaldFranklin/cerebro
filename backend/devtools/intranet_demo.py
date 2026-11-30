"""Run the intranet edition on disposable synthetic content, for its browser tests.

Takes the MCP token as one line on stdin and stops at end of input.
"""

import argparse
import http.client
import io
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from cerebro.bootstrap.settings import load_settings
from devtools.mcp_sample import create_sample
from devtools.web_demo import _populate, _stop
from devtools.web_tls import certificate, tls_relay


def _ready(process: subprocess.Popen[bytes], port: int, authority: str) -> None:
    deadline = time.monotonic() + 15
    while process.poll() is None and time.monotonic() < deadline:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
        try:
            conn.request("GET", "/api/overview", headers={"Host": authority, "X-Cerebro-Request": "1"})
            if conn.getresponse().status == 200 and process.poll() is None:
                return
        except OSError, http.client.HTTPException:
            pass
        finally:
            conn.close()
        time.sleep(0.05)
    raise RuntimeError("Fixture service did not start")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True, help="built web distribution")
    parser.add_argument("--scheme", choices=("http", "https"), default="https", help="how the browser reaches it")
    args = parser.parse_args()
    dist: Path = args.dist.resolve()
    if not (dist / "index.html").is_file():
        parser.error("build the web distribution first")

    def interrupt(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    line = sys.stdin.buffer.readline(1026)
    try:
        with TemporaryDirectory(prefix="cerebro-intranet-", dir="/tmp") as temp, ExitStack() as stack:
            directory = Path(temp)
            config = create_sample(directory / "instance")
            # The upstream fixture content. Its seeding also sets an owner password, which this edition never reads.
            original, sys.stdin = sys.stdin, io.TextIOWrapper(io.BytesIO(line))
            try:
                _populate(config, automation=True)
            finally:
                sys.stdin = original
            trust = certificate(directory)
            with socket.socket() as reserved:
                reserved.bind(("127.0.0.1", 0))
                port = reserved.getsockname()[1]
                external = stack.enter_context(tls_relay(port, trust.server)) if args.scheme == "https" else port
            origin = f"{args.scheme}://localhost:{external}"
            environment = {k: v for k, v in os.environ.items() if not k.startswith(("CEREBRO_", "GIT_"))}
            environment.update(
                CEREBRO_TOKEN=line.decode("ascii").strip(), CEREBRO_PORT=str(port), CEREBRO_ORIGIN=origin
            )
            command = [str(Path(sys.executable).with_name("cerebro-intranet")), "--config", str(config)]
            process = subprocess.Popen(
                [*command, "--web-dist", str(dist)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=environment,
            )
            stack.callback(_stop, process)
            _ready(process, port, f"localhost:{external}")
            info = {
                "origin": origin,
                "mcp_url": f"http://127.0.0.1:{port}/mcp",
                "certificate_public_key_pin": trust.public_key_pin,
                "content_repo": str(load_settings(config, {}).content_repo),
            }
            print(json.dumps(info), flush=True)
            while process.poll() is None:
                if select.select([sys.stdin], [], [], 0.25)[0]:
                    return 0
            raise RuntimeError("Fixture service exited")
    except KeyboardInterrupt:
        return 0
    except OSError, RuntimeError, ValueError:
        print("The browser fixture could not run.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
