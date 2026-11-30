#!/usr/bin/env bash
# Merge a pull request only when every check is green. The only sanctioned way to merge (AGENTS.md section 5).
# Usage: scripts/merge-pr.sh <pr-number> [--merge]
# Squashes by default. --merge creates a merge commit instead, for a pull request that brings one long-lived branch
# into another: a squash would drop the ancestry. It is refused into main and keeps the head branch, which may be
# long-lived.
set -euo pipefail

usage="usage: scripts/merge-pr.sh <pr-number> [--merge]"
pr="${1:?$usage}"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "error: PR number must be an integer" >&2; exit 2; }
method=(--squash --delete-branch)
refuse_main() {
  local base
  base="$(gh pr view "$pr" --json baseRefName -q .baseRefName)"
  [[ -n "$base" && "$base" != "main" ]] || { echo "error: --merge is not allowed into main" >&2; exit 2; }
}
# A check result can be older than the pull request's current base, and a pull request can edit its own workflow.
# So the tree to be merged into main is also inspected here for the files that mark an edition branch.
refuse_edition() {
  local base marked
  base="$(gh pr view "$pr" --json baseRefName -q .baseRefName)"
  [[ -n "$base" ]] || { echo "error: cannot read the base branch" >&2; exit 2; }
  [[ "$base" == "main" ]] || return 0
  git fetch --quiet origin "$1" && marked="$(git ls-tree --name-only "$1" -- EDITION-INTRANET docs/adr/intranet)" \
    || { echo "error: cannot inspect the head of the pull request" >&2; exit 1; }
  [[ -z "$marked" ]] || { echo "error: an edition branch is never merged into main" >&2; exit 2; }
}
if (( $# > 1 )); then
  [[ $# -eq 2 && "$2" == "--merge" ]] || { echo "$usage" >&2; exit 2; }
  method=(--merge)
  refuse_main
fi

branch="$(gh pr view "$pr" --json headRefName -q .headRefName)"

# GitHub can lag behind the branch tip; never merge a head that is not the pushed tip.
for _ in $(seq 1 30); do
  pr_head="$(gh pr view "$pr" --json headRefOid -q .headRefOid)"
  remote_head="$(git ls-remote origin "refs/heads/$branch" | cut -f1)"
  [[ -n "$remote_head" && "$pr_head" == "$remote_head" ]] && break
  sleep 10
done
[[ "$pr_head" == "$remote_head" ]] || { echo "error: PR head $pr_head differs from branch tip $remote_head" >&2; exit 1; }

# Wait for CI; fail on the first failing check, and refuse when no check exists at all.
checks="$(gh pr checks "$pr" 2>&1 || true)"
if grep -qi "no checks reported" <<<"$checks"; then
  for _ in $(seq 1 12); do
    sleep 10
    checks="$(gh pr checks "$pr" 2>&1 || true)"
    grep -qi "no checks reported" <<<"$checks" || break
  done
  grep -qi "no checks reported" <<<"$checks" && { echo "error: no checks reported for PR $pr" >&2; exit 1; }
fi
gh pr checks "$pr" --watch --fail-fast
gh pr checks "$pr" | awk -F'\t' '$2 != "pass" && $2 != "skipping" { bad=1 } END { exit bad }' \
  || { echo "error: not every check passed" >&2; exit 1; }

# Merge exactly the head that was verified; retry transient GitHub errors.
for attempt in 1 2 3 4; do
  # The base can be changed while the checks run; read it again right before merging.
  [[ "${method[0]}" != "--merge" ]] || refuse_main
  refuse_edition "$pr_head"
  if gh pr merge "$pr" "${method[@]}" --match-head-commit "$pr_head"; then
    echo "merged PR $pr at $pr_head"
    exit 0
  fi
  [[ "$(gh pr view "$pr" --json state -q .state)" == "MERGED" ]] && { echo "merged PR $pr"; exit 0; }
  sleep $((attempt * 10))
done
echo "error: could not merge PR $pr" >&2
exit 1
