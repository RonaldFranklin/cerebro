# Roadmap

Work one phase at a time. A phase is done only when all its acceptance criteria are met and this file and the
"Current status" section of `AGENTS.md` are updated. Plans and delivery records of finished phases (criteria
evidence, pull requests, decisions) are in [`plans/archive/`](plans/archive/), including the
[original scope and acceptance criteria](plans/archive/delivered-phases.md).

Status legend: ⬜ not started · 🟨 in progress · ✅ done

## Pending owner actions

Manual checkpoints:

| From | What the owner still does |
|---|---|
| Phase 3 | Run the [manual Claude Code and Codex checks](agent-integration.md#manual-check-in-claude-code-and-codex) and decide the [security checkpoint](plans/archive/phase-3.md#security-checkpoint-for-the-owner). |
| Phase 5 | Complete the [browser walkthrough](plans/archive/phase-5.md#7-open-the-interface-from-wsl) (translation, both listeners) and the visual and [security review](plans/archive/phase-5.md#security-checkpoint-for-the-owner). |
| Phase 6 | Run the hml restore drill: restore content and state as in [deployment, section G](deploy.md#g-accept-hml-before-promoting-to-prod). The deployment is already live, so take a fresh hml snapshot with a known test note first; the drill takes hml offline. |
| Phase 7 | Run the [real-client write walkthrough](agent-integration.md#inspect-the-same-client-writes-in-recent-changes) with Claude Code and Codex. |
| Intranet access mode | **Next deploy (Codex):** build the image on hml and test its container healthcheck there before promoting to prod. #136 changed the image of the standard mode too: it no longer sets `CEREBRO_PRIVATE_PORT`, and the healthcheck follows the access mode. It has not run in a real image. |

The Phase 4 checkpoint covered the Inbox, which [ADR-0023](adr/0023-no-legacy-compatibility.md) removed; it cannot
be run against current code. Its [record](plans/archive/phase-4.md#security-checkpoint-for-the-owner) is kept.

---

## ✅ Phase 0 — Bootstrap

`backend/` skeleton with `uv`, pytest, ruff, mypy `--strict`, import-linter contracts and GitHub Actions CI. The
"standard library only" contract is a custom type in `backend/devtools/import_contracts.py`, checked continuously by
`backend/tests/architecture/test_import_contracts.py`. *Done 2026-11-24.*

## ✅ Phase 1 — Domain and application core

[Domain model](domain-model.md) in pure Python, use cases against in-memory fakes and port contract tests.
*Done 2026-11-25*; the owner approved the security checkpoint the same day.
[Record](plans/archive/phase-1.md).

## ✅ Phase 2 — Outbound adapters

Filesystem note repository, git, Fernet, SQLite index and state store, system adapters and a minimal composition
root. *Done 2026-11-25.* Owner decisions: no MAC for token rows
([accepted risk](architecture.md#accepted-risks-owner-decision-2026-11-25)); `types-pyyaml` approved as a development
dependency. [Record](plans/archive/phase-2.md).

## ✅ Phase 3 — CLI and read-only MCP

Owner CLI and four authenticated MCP read tools over streamable HTTP and a stdio bridge.
*Delivered and approved 2026-11-25*; manual checks pending (above). [Record](plans/archive/phase-3.md).

## ✅ Phase 4 — Inbox

Retired. The proposal and approval flow, *delivered 2026-11-25*, was replaced by Phase 7 and removed by
[ADR-0023](adr/0023-no-legacy-compatibility.md). [Record](plans/archive/phase-4.md).

## ✅ Phase 5 — HTTP API and web UI

Owner browser login, overview, search, sanitized reader, graph, editor and health on the same listeners as MCP
([ADR-0019](adr/0019-owner-browser-api.md)). *Delivered and approved*; manual reviews pending (above).
[Record](plans/archive/phase-5.md).

## ✅ Phase 7 — Direct agent writes

Delivered before Phase 6. Agents with the `write` scope create and update notes after deterministic validation, with
attributed Git commits, optimistic concurrency and per-token limits; the write guide is loaded on demand and the
private **Recent changes** view shows actor, time, note and diff ([ADR-0020](adr/0020-direct-agent-writes.md)).
Follow-ups: readable ids ([ADR-0021](adr/0021-readable-note-ids.md)), the `core` scope
([ADR-0022](adr/0022-core-scope.md)), legacy removal (ADR-0023) and create replay from Git
([ADR-0024](adr/0024-create-replay-from-git.md)). An invalid committed note blocks edits and links to that note.
Other notes remain writable, and server errors release the write quota reservation. [Record](plans/archive/phase-7.md).

Pre-deploy maintenance preserves dirty content checkouts under the state directory before startup, writes and rebuilds.

## ✅ Phase 6 — Deploy (hml, prod)

The owner confirmed on 2026-11-26 that the server deployment is done and in production, and marked the phase done with
one checkpoint open: the hml restore drill (above).
[Approved plan and local validation record](plans/phase-6.md).

- WSL acceptance passed with synthetic content, including startup, health, MCP, browser access, loopback publication and restart persistence.
- Dockerfile(s), `deploy/compose.yaml` with `cerebro-hml` and `cerebro-prod` projects, healthchecks,
  restart policy, log rotation, separate volumes.
- Server installation with separate hml and prod environments and images tagged `cerebro-backend:git-<sha>`.
- `tailscale serve` HTTPS in front of the private listener (owner browser).
- Public listener behind a dedicated Cloudflare Tunnel: Access protects the web UI, `/mcp` bypasses Access and needs
  the bearer token. The public ceiling is `restricted`, so each token's ceiling decides
  ([ADR-0028](adr/0028-token-decides-public-access.md)). Agents need only the public URL and a token.
- Backup pushes the content repository to a private GitHub remote, snapshots SQLite and copies the owner verifier. Escrow the Fernet key separately.
- Scheduled jobs are set outside the host's planned downtime.

**Known operational errors from the audit, addressed in deployment preparation**

- **12. Docker bind and exposure.** Container mode uses the private listener on a project bridge. Compose checks and the WSL trial verified a single host-loopback publication. [ADR-0027](adr/0027-container-loopback-publication.md)
- **13. Backup.** The backup command pairs the content revision with a SQLite snapshot and the owner verifier. Quarantine and the derived index are excluded. The maintenance example schedules Git garbage collection separately. [Backup and restore](../deploy/backup.md)
- **14. Operating documentation.** The README covers credentials, tokens and startup. The architecture inventory places the owner verifier under the state directory and lists the implemented adapters. [Quickstart](../README.md) · [Architecture](architecture.md)

**Pending:** restore of content and state tested on hml.

## 🟨 Phase 8 — Public owner UI and visual redesign

Approved on 2026-11-27. [Plan](plans/phase-8.md).

1. ✅ Opt-in full owner access on the public listener (default `internal`)
   ([ADR-0029](adr/0029-owner-browser-full-access-on-public-listener.md)).
2. ✅ Dark theme, self-hosted fonts and the new layout.
3. ✅ Redesigned screens: graph, note, edit, Recent changes, health and sign in, with the
   [new data they need](plans/phase-8-data.md).
4. ✅ Live agent activity in the graph ([ADR-0031](adr/0031-usage-counters-and-live-activity.md)).

All steps are merged. Pending: deployment, including the image build and the live channel through the deployed proxy.

**Acceptance:** each step keeps backend and browser tests green; no new dependency without owner review.

## 🟨 Intranet access mode

Approved on 2026-11-30: one application with a configured access mode, replacing the branch `edition/intranet`.
[ADR-0032](adr/0032-intranet-access-mode.md), [plan](plans/intranet-mode.md).

## ⬜ Phase 9 — Later

- Verify the Cloudflare Access assertion in the application (needs an ADR; see [ADR-0029](adr/0029-owner-browser-full-access-on-public-listener.md)).
- **Next:** OAuth on `/mcp` for cloud chat connectors (ChatGPT, claude.ai) that cannot send a static bearer header.
- "Agent path" view in the graph (which notes an agent read in a session).
- Semantic search (embeddings) as an additional `SearchIndex` adapter, if FTS proves insufficient.
