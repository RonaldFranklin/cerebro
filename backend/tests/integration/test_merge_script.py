"""``scripts/merge-pr.sh`` against stand-ins for ``gh`` and ``git``."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "merge-pr.sh"

_GH = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$*" in
  *headRefName*) echo topic ;;
  *headRefOid*) echo abc123 ;;
  *baseRefName*)
    if grep -q "^pr checks" "$FAKE_LOG"; then echo "$FAKE_LATER_BASE"; else echo "$FAKE_BASE"; fi ;;
  "pr checks"*) printf 'Backend checks\\t%s\\t1s\\turl\\n' "$FAKE_CHECK" ;;
esac
"""
_GIT = """#!/usr/bin/env bash
echo "git $*" >> "$FAKE_LOG"
case "$1" in
  ls-remote) printf 'abc123\\trefs/heads/topic\\n' ;;
  fetch) exit "${FAKE_FETCH:-0}" ;;
  ls-tree) [[ -z "$FAKE_MARKED" ]] || echo "$FAKE_MARKED" ;;
esac
"""


def run(
    tmp_path: Path,
    *args: str,
    base: str = "edition/example",
    check: str = "pass",
    later_base: str | None = None,
    marked: str = "",
    fetch: int = 0,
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
        "FAKE_MARKED": marked,
        "FAKE_FETCH": str(fetch),
        "FAKE_LATER_BASE": base if later_base is None else later_base,
    }
    done = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, timeout=30, check=False)
    return done.returncode, [line for line in log.read_text().splitlines() if line.startswith("pr merge")]


def test_squashes_by_default(tmp_path: Path) -> None:
    assert run(tmp_path, "7", base="main") == (0, ["pr merge 7 --squash --delete-branch --match-head-commit abc123"])


def test_merge_commit_into_a_long_lived_branch(tmp_path: Path) -> None:
    assert run(tmp_path, "7", "--merge") == (0, ["pr merge 7 --merge --match-head-commit abc123"])


@pytest.mark.parametrize("base", ["main", ""])
def test_merge_commit_refused_into_main_or_an_unknown_base(tmp_path: Path, base: str) -> None:
    assert run(tmp_path, "7", "--merge", base=base) == (2, [])


def test_a_base_retargeted_to_main_while_checks_run_is_refused(tmp_path: Path) -> None:
    assert run(tmp_path, "7", "--merge", later_base="main") == (2, [])


@pytest.mark.parametrize("args", [("7", "--rebase"), ("7", "--merge", "extra"), ("7", ""), ("x", "--merge")])
def test_other_arguments_are_refused(tmp_path: Path, args: tuple[str, ...]) -> None:
    assert run(tmp_path, *args) == (2, [])


@pytest.mark.parametrize("args", [("7",), ("7", "--merge")])
def test_a_failing_check_merges_nothing(tmp_path: Path, args: tuple[str, ...]) -> None:
    status, merges = run(tmp_path, *args, check="fail")
    assert status != 0
    assert merges == []


@pytest.mark.parametrize("marker", ["EDITION-INTRANET", "docs/adr/intranet"])
def test_an_edition_tree_is_never_merged_into_main(tmp_path: Path, marker: str) -> None:
    assert run(tmp_path, "7", base="main", marked=marker) == (2, [])


def test_a_base_retargeted_to_main_does_not_carry_an_edition_into_it(tmp_path: Path) -> None:
    assert run(tmp_path, "7", later_base="main", marked="EDITION-INTRANET") == (2, [])


def test_an_edition_tree_merges_into_its_own_branch(tmp_path: Path) -> None:
    status, merges = run(tmp_path, "7", marked="EDITION-INTRANET")
    assert (status, len(merges)) == (0, 1)


def test_nothing_merges_into_main_when_the_head_cannot_be_inspected(tmp_path: Path) -> None:
    status, merges = run(tmp_path, "7", base="main", fetch=1)
    assert status != 0
    assert merges == []


def test_the_head_that_is_merged_is_the_one_inspected_for_both_markers(tmp_path: Path) -> None:
    assert run(tmp_path, "7", base="main")[0] == 0
    calls = (tmp_path / "calls").read_text().splitlines()
    assert "git fetch --quiet origin abc123" in calls
    assert "git ls-tree --name-only abc123 -- EDITION-INTRANET docs/adr/intranet" in calls
