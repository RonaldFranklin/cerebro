"""The edition mirrors parts of some upstream files (ADR I-0001).

When a merge from ``main`` changes one, port what applies into the mirror, then update the hash here.
"""

import hashlib
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "src" / "cerebro"
MIRRORED = {
    # Mirrored by ``adapters/inbound/intranet_browser.py``.
    "adapters/inbound/browser_api.py": "12227a22b0ab973209c2887c6f8a290ec03a6afece1284b4768b32b983daa39d",
    # Mirrored by ``adapters/inbound/intranet_activity.py``.
    "adapters/inbound/browser_activity.py": "548dee254e11c0aac59db334dfda4023e09eab8f36e4fb5b0c3b1e7ff74dddb8",
    # Mirrored by ``bootstrap/intranet.py``.
    "bootstrap/mcp.py": "6caa7753cd2422cf2cb6cb67735424c8cf2b3cdbf6f2726e104713d567be9d0b",
}


@pytest.mark.parametrize("path", sorted(MIRRORED))
def test_a_mirrored_upstream_file_is_unchanged(path: str) -> None:
    found = hashlib.sha256((SOURCE / path).read_bytes()).hexdigest()
    assert found == MIRRORED[path], f"{path} changed: review the intranet mirror, then record {found}"
