"""The intranet edition's image, Compose model and published environment example (ADR I-0001).

``scripts/intranet-smoke.sh`` runs the install guide's command blocks against Docker in CI.
"""

import shlex
import tomllib
from pathlib import Path

import yaml

REPOSITORY = Path(__file__).resolve().parents[3]
DEPLOY = REPOSITORY / "deploy" / "intranet"


def _compose() -> dict[str, object]:
    return dict(yaml.safe_load((DEPLOY / "compose.yaml").read_text(encoding="utf-8")))


def _example() -> dict[str, str]:
    text = (DEPLOY / ".env.example").read_text(encoding="utf-8")
    words = (word for line in text.splitlines() for word in shlex.split(line, comments=True))
    return dict(word.split("=", 1) for word in words)


def test_only_the_edition_entry_point_serves() -> None:
    project = tomllib.loads((REPOSITORY / "backend" / "pyproject.toml").read_text(encoding="utf-8"))
    assert set(project["project"]["scripts"]) == {"cerebro", "cerebro-intranet"}
    dockerfile = (REPOSITORY / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["cerebro-intranet", "--web-dist", "/opt/cerebro/web"]' in dockerfile
    assert "CEREBRO_HOST=0.0.0.0 CEREBRO_PORT=8765" in dockerfile
    assert "CEREBRO_PRIVATE_PORT" not in dockerfile
    assert "CEREBRO_TOKEN" not in dockerfile


def test_one_service_with_a_required_token_published_on_loopback_by_default() -> None:
    services = _compose()["services"]
    assert isinstance(services, dict)
    [service] = services.values()
    environment = service["environment"]
    assert environment["CEREBRO_TOKEN"].startswith("${CEREBRO_TOKEN:?")
    assert environment["CEREBRO_ORIGIN"].startswith("${CEREBRO_ORIGIN:?")
    assert service["ports"] == ["${CEREBRO_BIND_ADDRESS:-127.0.0.1}:${CEREBRO_PUBLISH_PORT:-8765}:8765"]
    assert not {"command", "entrypoint", "network_mode", "privileged"} & service.keys()


def test_the_example_holds_no_token_and_names_every_required_variable() -> None:
    example = _example()
    assert example["CEREBRO_TOKEN"] == ""
    text = (DEPLOY / "compose.yaml").read_text(encoding="utf-8")
    required = {part.split(":?")[0] for part in text.split("${")[1:] if ":?" in part.split("}")[0]}
    assert required <= example.keys()
    assert example["CEREBRO_BIND_ADDRESS"] == "127.0.0.1"
