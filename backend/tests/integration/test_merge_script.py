"""``scripts/merge-pr.sh`` against stand-ins for ``gh`` and ``git``."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "merge-pr.sh"

_GH = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$*" in
  *headRefName*) echo "$FAKE_HEAD" ;;
  *headRefOid*) echo abc123 ;;
  *baseRefName*) echo "$FAKE_BASE" ;;
  "pr checks"*) printf 'Backend checks\\t%s\\t1s\\turl\\n' "$FAKE_CHECK" ;;
esac
"""
_GIT = """#!/usr/bin/env bash
printf 'abc123\\trefs/heads/topic\\n'
"""


def run(
    tmp_path: Path, *args: str, base: str = "edition/example", check: str = "pass", head: str = "topic"
) -> tuple[int, list[str]]:
    for name, body in (("gh", _GH), ("git", _GIT)):
        tool = tmp_path / name
        tool.write_text(body)
        tool.chmod(0o755)
    log = tmp_path / "calls"
    log.touch()
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "FAKE_LOG": str(log),
        "FAKE_BASE": base,
        "FAKE_CHECK": check,
        "FAKE_HEAD": head,
    }
    done = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, timeout=30, check=False)
    return done.returncode, [line for line in log.read_text().splitlines() if line.startswith("pr merge")]


def test_squashes_by_default(tmp_path: Path) -> None:
    assert run(tmp_path, "7", base="main") == (0, ["pr merge 7 --squash --delete-branch --match-head-commit abc123"])


def test_merge_commit_into_a_long_lived_branch(tmp_path: Path) -> None:
    assert run(tmp_path, "7", "--merge") == (0, ["pr merge 7 --merge --delete-branch --match-head-commit abc123"])


@pytest.mark.parametrize("base", ["main", ""])
def test_merge_commit_refused_into_main_or_an_unknown_base(tmp_path: Path, base: str) -> None:
    assert run(tmp_path, "7", "--merge", base=base) == (2, [])


@pytest.mark.parametrize("head", ["main", ""])
def test_merge_commit_refused_when_the_head_is_main_or_unknown(tmp_path: Path, head: str) -> None:
    assert run(tmp_path, "7", "--merge", head=head) == (2, [])


@pytest.mark.parametrize("args", [("7", "--rebase"), ("7", "--merge", "extra"), ("7", ""), ("x", "--merge")])
def test_other_arguments_are_refused(tmp_path: Path, args: tuple[str, ...]) -> None:
    assert run(tmp_path, *args) == (2, [])


@pytest.mark.parametrize("args", [("7",), ("7", "--merge")])
def test_a_failing_check_merges_nothing(tmp_path: Path, args: tuple[str, ...]) -> None:
    status, merges = run(tmp_path, *args, check="fail")
    assert status != 0
    assert merges == []
