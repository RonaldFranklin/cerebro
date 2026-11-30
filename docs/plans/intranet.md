# Plan: intranet edition

Decision record: [ADR-0032](../adr/0032-intranet-edition.md). Branch: `edition/intranet`, created from `main` at
`3be032d`. Status: **planned**; nothing below is implemented until its step is merged.

## 1. Rules of the branch

- Every pull request targets `edition/intranet`. The branch is never merged into `main`.
- One branch per step, named `intranet/<topic>` (Git cannot hold both `edition/intranet` and
  `edition/intranet/<topic>`).
- `AGENTS.md` applies: independent review, green CI, merge only with `scripts/merge-pr.sh`, and handover to the owner
  for ADR, security or dependency changes.
- No new dependency is planned.
- Prefer new files. Change an upstream file only to wire the edition or to remove a feature from it.
- Domain code and existing use cases are not modified.

## 2. Design

| Concern | New code | Upstream code reused unchanged |
|---|---|---|
| Static token | `application/use_cases/authenticate_static_token.py` (standard library only) | `AuthenticateTokenRequest`, `AccessContext`, `hash_token_secret` |
| Client name | `adapters/inbound/intranet_mcp.py`, a wrapper around `http_app` | `mcp_http`, `mcp_tools` |
| Client activity in Health | `application/use_cases/client_activity.py` | `UsageCounters`, `RecordTokenUse`, `TokenActivityRow` |
| Browser API | `adapters/inbound/intranet_browser.py` | `browser_http`, `browser_reads`, `browser_edit`, `browser_history`, `browser_assets` |
| Composition | `bootstrap/intranet.py`, entry point `cerebro-intranet` | `build_container`, `bootstrap/observe` |

**MCP wrapper.** It authenticates the bearer token first; a request that fails reaches `http_app` untouched and gets
401 with its body unread. For an authenticated request it reads the bounded body, takes the client name from
`initialize`, the `_meta` envelope or the session header, puts it in a context variable that the static authentication
reads, removes the session header before `http_app` (which refuses one) and adds it to the `initialize` response.
The name is both the agent name and the credential id, so usage counters, activity, quota and `Written-by` follow it
without changing those use cases.

**Browser.** The new API installs the same read, edit and history routes with an owner context at `restricted`. It
keeps the `Origin`, content type, JSON depth, body size, control character and no-store rules of `browser_api`.
The activity stream is the upstream `activity_stream` behind a small wrapper that supplies an always-open session
check; if that proves contrived in review, step 3 changes `browser_activity` to take the check as a parameter instead.

**Drift guard.** A test records the content hash of each upstream file the edition mirrors (`browser_api.py`, and the
parts of `bootstrap/mcp.py` copied into the composition). A merge that changes one fails until someone ports the change
and updates the hash.

**Upstream tests.** Tests of removed behaviour are excluded from collection in new `conftest.py` files (and Playwright
`testIgnore`), each exclusion with its reason, so upstream test files stay unedited. Where a file mixes removed and
retained behaviour, the retained cases are covered by edition tests before the file is excluded.

## 3. Configuration

| Variable | Meaning | Default |
|---|---|---|
| `CEREBRO_TOKEN` | the fixed MCP token | required |
| `CEREBRO_HOST` | numeric bind address | `127.0.0.1` (the container binds all its interfaces) |
| `CEREBRO_PORT` | listener port | `8765` |
| `CEREBRO_ORIGIN` | the URL people open, `http` or `https` | `http://localhost:<port>` |

The content, state, index, key, Git and quota settings are unchanged.

## 4. Steps

| # | Pull request | Scope | Acceptance |
|---|---|---|---|
| 1 | ADR and plan | ADR-0032, this plan, branch note in `AGENTS.md`, CI on pushes to the branch | owner approves |
| 2 | MCP with a static token | static authentication, client name, wrapper, `cerebro-intranet` serving `/mcp` | missing or short token stops the start; wrong token 401 with the body unread; right token has `restricted`, `read`, `write`, `core`; attribution from `clientInfo` in both protocol eras; `agent` fallback; token absent from logs and output |
| 3 | Open UI and one listener | edition browser API, activity stream, web UI without sign-in, Health entrance, origin rules | UI and every screen work without sign-in, over HTTP and HTTPS; foreign `Host` and `Origin` refused; no cookie is set; browser tests pass |
| 4 | Removal, deployment, docs | client activity replaces the token table; token and password CLI commands removed; `cerebro-mcp` entry points replaced; Dockerfile; `deploy/intranet/compose.yaml`; `.env.example`; installation README for Claude Code, Codex and VS Code; sync guide; sync merge option | no entry point reaches a removed feature; Compose model test; documented commands checked |

Steps 3 and 4 branch from the edition after the previous step is merged. After each step, record progress in Cérebro.

## 5. Bringing `main` into the edition

```bash
git fetch origin
git switch -c intranet/sync-YYYY-MM-DD origin/edition/intranet
git merge origin/main        # resolve, then run every quality gate
git push -u origin HEAD
gh pr create --base edition/intranet
```

A sync pull request must be merged with a **merge commit**. A squash would drop the link to `main` and bring the same
conflicts back on the next sync. `scripts/merge-pr.sh` only squashes, so step 4 adds an explicit `--merge` option with
the same green-check guarantees.

Files expected to conflict: `AGENTS.md`, `README.md`, `.env.example`, `.github/workflows/ci.yml`, `Dockerfile`,
`backend/pyproject.toml`, `docs/adr/README.md`, `adapters/inbound/cli.py`, `bootstrap/cli.py` and, in `web/`,
`src/main.tsx`, `src/api.ts`, `src/Shell.tsx`, `src/Health.tsx`, `src/TokenTable.tsx` and the test configuration.
`main` will also number an ADR 0032; keep both files and both index rows.
