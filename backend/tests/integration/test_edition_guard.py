"""The CI step that keeps an edition branch out of ``main``, run as CI runs it."""

import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "edition-guard.yml"


def guard() -> tuple[str, str]:
    job = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["edition-guard"]
    [script] = [step["run"] for step in job["steps"] if "run" in step]
    return str(job["if"]), str(script)


def run(directory: Path) -> int:
    return subprocess.run(["bash", "-eo", "pipefail", "-c", guard()[1]], cwd=directory, timeout=30).returncode


def test_the_guard_applies_to_main_only() -> None:
    assert guard()[0] == "github.base_ref == 'main' || github.ref == 'refs/heads/main'"


def test_a_change_of_base_runs_the_guard_again() -> None:
    # YAML 1.1 reads the key ``on`` as a boolean.
    triggers = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[True]
    assert "edited" in triggers["pull_request"]["types"]
    assert triggers["push"] == {"branches": ["main"]}


def test_a_tree_without_markers_passes(tmp_path: Path) -> None:
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    assert run(tmp_path) == 0


@pytest.mark.parametrize("marker", ["EDITION-INTRANET", "docs/adr/intranet/I-0001.md", "docs/adr/intranet"])
def test_either_marker_fails(tmp_path: Path, marker: str) -> None:
    path = tmp_path / marker
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    assert run(tmp_path) == 1


def test_a_dangling_link_in_a_markers_place_fails(tmp_path: Path) -> None:
    (tmp_path / "EDITION-INTRANET").symlink_to("absent")
    assert run(tmp_path) == 1
